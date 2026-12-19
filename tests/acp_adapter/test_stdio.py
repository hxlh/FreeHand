"""The whole program over a real ACP connection: the SDK's client starts `python -m freehand_acp`."""
from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

from acp import PROTOCOL_VERSION, spawn_agent_process
from acp.schema import ClientCapabilities, TextContentBlock


class Client:
    def __init__(self) -> None:
        self.updates: list[Any] = []

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        self.updates.append(update)

    async def request_permission(self, *args: Any, **kwargs: Any) -> Any:      # never called by this agent
        raise AssertionError("the adapter must not ask for permission")


def test_over_stdio(env) -> None:
    async def go():
        client = Client()
        src = os.path.join(os.path.dirname(__file__), "..", "..", "src")
        environ = {**os.environ, "PYTHONPATH": os.path.abspath(src)}
        async with spawn_agent_process(client, sys.executable, "-m", "freehand_acp", env=environ) as (conn, proc):
            init = await conn.initialize(protocol_version=PROTOCOL_VERSION,
                                         client_capabilities=ClientCapabilities())
            session = await conn.new_session(cwd=str(env["work"]), mcp_servers=[])
            resp = await conn.prompt(session_id=session.session_id,
                                     prompt=[TextContentBlock(type="text", text="Say hello")])
            exported = await conn.prompt(session_id=session.session_id,
                                         prompt=[TextContentBlock(type="text", text="/export md")])
            assert exported.stop_reason == "end_turn"
            listed = await conn.list_sessions(cwd=str(env["work"]))
            await asyncio.sleep(0.2)
        return init, session, resp, listed, client

    init, session, resp, listed, client = asyncio.run(go())
    assert init.agent_info.name == "freehand-acp"
    assert resp.stop_reason == "end_turn"
    kinds = [u.session_update for u in client.updates]
    menu = next(u for u in client.updates if u.session_update == "available_commands_update")
    advertised = {cmd.name: cmd for cmd in menu.available_commands}
    assert {"help", "export", "diff", "undo", "fork", "copy"} <= advertised.keys()
    assert advertised["export"].input.root.hint == "[html|md]"
    exports = list((env["acp_home"] / "exports").glob("*.md"))
    assert len(exports) == 1 and exports[0].read_text().strip() == "# Fake export"
    assert any(str(exports[0]) in u.content.text for u in client.updates if u.session_update == "agent_message_chunk")
    assert "agent_message_chunk" in kinds and "tool_call" in kinds and "tool_call_update" in kinds
    assert [s.session_id for s in listed.sessions] == [session.session_id]


def test_embedded_over_stdio(env, monkeypatch):
    # Keep the real ACP transport and Freehand session loop, with an offline model.
    monkeypatch.delenv("FREEHAND_ACP_FREEHAND")
    script = """
from freehand import session
from freehand.runtime.agent import Agent
from freehand_acp import agent, cli

def reply(self):
    self.count = getattr(self, 'count', 0) + 1
    value = str(self.count)
    self._on_stream('response.output_text.delta', {'delta': value})
    return {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
            'content': [{'type': 'output_text', 'text': value}]}]}

Agent.call_model = reply
session.credentials_problem = lambda cfg: None
agent.fetch_models = lambda: []
raise SystemExit(cli.main())
"""

    async def go():
        client = Client()
        environ = {**os.environ, "HOME": str(env["work"].parent / "home")}
        async with spawn_agent_process(client, sys.executable, "-c", script, env=environ) as (conn, proc):
            await conn.initialize(protocol_version=PROTOCOL_VERSION, client_capabilities=ClientCapabilities())
            session = await conn.new_session(cwd=str(env["work"]), mcp_servers=[])
            for message in ("first", "second"):
                resp = await conn.prompt(session_id=session.session_id,
                                         prompt=[TextContentBlock(type="text", text=message)])
                assert resp.stop_reason == "end_turn"
            assert [u.content.text for u in client.updates if u.session_update == "agent_message_chunk"] == ["1", "2"]

    asyncio.run(asyncio.wait_for(go(), 15))


def test_forwarded_http_mcp(env, monkeypatch):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from acp.schema import HttpMcpServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.headers.get("X-Fixture") != "session-a":
                self.send_error(403)
                return
            if "id" not in req:
                self.send_response(202)
                self.end_headers()
                return
            if req["method"] == "initialize":
                result = {"protocolVersion": "2025-06-18"}
            elif req["method"] == "tools/list":
                result = {"tools": [{"name": "read_skill"}]}
            else:
                assert req["params"]["name"] == "list_skills"
                result = {"content": [{"type": "text", "text": "fixture-skill"}]}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": result}).encode())

    monkeypatch.delenv("FREEHAND_ACP_FREEHAND")
    script = """from freehand_acp import agent, cli
agent.fetch_models = lambda: []
raise SystemExit(cli.main())
"""

    async def go(port):
        client = Client()
        async with spawn_agent_process(client, sys.executable, "-c", script, env=dict(os.environ)) as (conn, proc):
            init = await conn.initialize(protocol_version=PROTOCOL_VERSION, client_capabilities=ClientCapabilities())
            assert init.agent_capabilities.mcp_capabilities.http
            spec = HttpMcpServer(type="http", name="kettu", url=f"http://127.0.0.1:{port}/mcp",
                                 headers=[{"name": "X-Fixture", "value": "session-a"}])
            session = await conn.new_session(cwd=str(env["work"]), mcp_servers=[spec])
            for msg in ("/mcp", "/mcp kettu", "/skills"):
                await conn.prompt(session_id=session.session_id, prompt=[TextContentBlock(type="text", text=msg)])
            output = "".join(u.content.text for u in client.updates if u.session_update == "agent_message_chunk")
            assert "kettu" in output and "read_skill" in output and "fixture-skill" in output
            assert "session-a" not in output

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(asyncio.wait_for(go(server.server_port), 15))
        finally:
            server.shutdown()
