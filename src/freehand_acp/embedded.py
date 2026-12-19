"""One Freehand Agent per active ACP session. Only the worker runs blocking Freehand code."""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any, AsyncIterator

from freehand import hooks, session, ui, usercommands
from freehand.runtime.agent import Agent, Cancelled, SessionBusy

from freehand_acp import native, session_mcp


class SessionAgent(Agent):
    cwd: Path
    mcp_context = ""

    def load_prompt(self) -> None:
        super().load_prompt()
        if self.mcp_context:
            self.prompt += "\n" + self.mcp_context

    def run_turn(self, interactive: bool = False) -> tuple[str, str]:
        # submit holds the native session lock here. Never change the process cwd.
        run = super().run_turn
        try:
            return native.with_checkpoint(self, self.cwd, lambda: run(interactive=interactive))
        except Cancelled:
            # v0.1.5 leaves repair to its caller. Do it before submit releases the lock.
            self.interrupted()
            raise


class Runtime:
    def __init__(self) -> None:
        self.agent: SessionAgent | None = None

    def close(self) -> None:
        agent, self.agent = self.agent, None
        if agent is not None and hasattr(agent.provider, "close"):
            agent.provider.close()

    def open(self, cwd: Path, directory: Path | None, overrides: dict[str, str]) -> SessionAgent:
        if self.agent and (directory != self.agent.h or cwd != self.agent.cwd):
            self.close()
        if self.agent is None:
            directory = directory or session.create(cwd, interactive=True, overrides=overrides)
            agent = SessionAgent(directory)
            agent.cwd = cwd
            agent.log_to_stderr = False
            hooks.attach(agent, directory, cwd)
            agent.start()
            self.agent = agent
        agent = self.agent
        agent.load_config()
        if overrides.get("model") and overrides["model"] != agent.cfg["model"]:
            agent.cfg.update(session.model_changes(agent.cfg, overrides["model"]))
        agent.cfg.update(overrides)
        agent.reset_cancel()
        return agent


class EmbeddedRun:
    """Per-turn queue. Freehand's JsonEvents already knows the schema used by Translator."""

    def __init__(self, runtime: Runtime, cwd: str, directory: Path | None, message: str,
                 model: str | None, effort: str | None):
        self.runtime, self.cwd, self.directory = runtime, Path(cwd), directory
        self.message = message
        self.overrides = {k: v for k, v in (("model", model), ("reasoning_effort", effort)) if v}
        self.cancelled = False
        self.active: SessionAgent | None = None
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.worker: asyncio.Future[int] | None = None
        self.untrusted = False
        self.mcp_socket: str | None = None
        self.mcp_context = ""

    async def start(self) -> None:
        loop = asyncio.get_running_loop()

        def send(event: dict[str, Any] | None) -> None:
            loop.call_soon_threadsafe(self.queue.put_nowait, event)

        class Events(ui.JsonEvents):
            def emit(self, obj: dict[str, Any]) -> None:
                send(obj)

        def work() -> int:
            try:
                if self.cancelled:
                    return 130
                if self.directory is None:
                    cfg = session.new_config(self.cwd, interactive=True, overrides=self.overrides)
                    problem = session.credentials_problem(cfg)
                    if problem:
                        send({"type": "result", "status": "error", "summary": problem})
                        return 2
                agent = self.runtime.open(self.cwd, self.directory, self.overrides)
                self.active = agent
                agent.observer = Events(None)
                send({"type": "session", "schema": ui.JSON_SCHEMA, "id": agent.h.name})
                if self.cancelled:
                    return 130
                problem = session.credentials_problem(agent.cfg)
                if problem:
                    send({"type": "result", "status": "error", "summary": problem})
                    return 2
                trusted = agent.cfg.get("project_instructions", True) is not False
                message = self.message
                if not agent.items:
                    self.untrusted = not trusted and bool(session.project_files(self.cwd) or
                        session.skills(self.cwd) != session.skills(self.cwd, project=False))
                    message = session.context_block(self.cwd, project=trusted) + message
                else:
                    message = usercommands.expand(self.cwd, message, project=trusted, taken=ui.COMMANDS) or message
                if agent.mcp_context != self.mcp_context:
                    agent.mcp_context = self.mcp_context
                    agent.load_prompt()
                if self.mcp_socket:
                    policy = agent.cfg.get("shell_environment_policy") or {}
                    agent.cfg["shell_environment_policy"] = {
                        **policy, "set": {**(policy.get("set") or {}), session_mcp.SOCKET: self.mcp_socket}}
                status, summary = agent.submit(message, clear_cancel=False)
                send({"type": "result", "status": status, "summary": summary})
                return int(status in ("error", "stopped_usage_limit"))
            except Cancelled:
                send({"type": "result", "status": "interrupted"})
                return 130
            except Exception as exc:
                with contextlib.suppress(Exception):
                    self.runtime.close()
                detail = str(exc) if isinstance(exc, SessionBusy) else f"Freehand runtime failed ({type(exc).__name__})"
                send({"type": "result", "status": "error", "summary": detail})
                return 1
            finally:
                if self.active:
                    self.active.observer = None
                self.active = None
                send(None)

        self.worker = loop.run_in_executor(None, work)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while (event := await self.queue.get()) is not None:
            yield event

    async def wait(self) -> int:
        assert self.worker is not None
        return await asyncio.shield(self.worker)

    async def cancel(self) -> None:
        self.cancelled = True
        agent = self.active
        if agent is not None:
            agent.cancel()
        if self.worker is not None:
            await self.wait()
