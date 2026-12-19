"""ACP-provided servers live only in memory. Bash gets a private per-turn socket."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import socket
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

SOCKET = "FREEHAND_ACP_MCP_SOCKET"
COMMAND = shlex.join([sys.executable, "-I", str(Path(__file__).resolve())])


def client_main(args: list[str]) -> int:
    if args and args[0] == "call" and len(args) == 4 and args[-1] == "-":
        args[-1] = sys.stdin.read()
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(os.environ[SOCKET])
            client.sendall(json.dumps(args).encode() + b"\n")
            with client.makefile("rb") as stream:
                code, output = json.load(stream)
        print(output)
        return code
    except (OSError, KeyError, ValueError):
        print("No active ACP MCP connection.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(client_main(sys.argv[1:]))


def servers(entries: list[Any] | None, cwd: str) -> dict[str, dict[str, Any]]:
    result = {}
    for entry in entries or []:
        raw = entry if isinstance(entry, dict) else entry.model_dump(by_alias=True)
        name = raw["name"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name) or name in result:
            raise ValueError("Invalid or duplicate server name")
        kind = raw.get("type", "http" if "url" in raw else "stdio")
        if kind == "http" and raw["url"].startswith(("http://", "https://")):
            spec = {"url": raw["url"], "headers": {h["name"]: h["value"] for h in raw["headers"]}}
        elif kind == "stdio" and raw["command"]:
            spec = {"command": raw["command"], "args": raw["args"], "cwd": cwd,
                    "env": {v["name"]: v["value"] for v in raw["env"]}}
        else:
            raise ValueError("Unsupported MCP transport")
        result[name] = spec
    return result


def execute(specs: dict[str, Any], args: list[str], timeout: float = 120) -> tuple[int, str]:
    from freehand import mcp

    if not (2 <= len(args) <= 4 and all(isinstance(arg, str) for arg in args)):
        return 1, "Expected tools SERVER [TOOL] or call SERVER TOOL [JSON]."
    op, name, *rest = args
    if name not in specs:
        return 1, "Unknown ACP MCP server."
    try:
        with mcp.open_client(name, specs[name], timeout=timeout) as client:
            if op == "tools":
                tools = client.tools()
                if rest:
                    tool = next((t for t in tools if t["name"] == rest[0]), None)
                    return (0, json.dumps(tool, ensure_ascii=False)) if tool else (1, "Unknown tool.")
                return 0, "\n".join(t["name"] for t in tools) or "(none)"
            if op == "call" and rest:
                values = json.loads(rest[1]) if len(rest) == 2 else {}
                if not isinstance(values, dict):
                    return 1, "Expected a JSON object."
                result = client.call(rest[0], values)
                return int(bool(result.get("isError"))), mcp.result_text(result)
    except Exception:
        # Transport diagnostics can contain the URL, argv, server stderr or headers.
        return 1, "ACP MCP request failed."
    return 1, "Expected tools or call."


def context(specs: dict[str, Any]) -> str:
    from freehand import mcp

    if not specs:
        return ""
    note = mcp.note(list(specs), COMMAND)
    if "kettu" in specs:
        note += (f"\nKettu session skills: use `{COMMAND} call kettu list_skills '{{}}'` to discover them "
                 f"and `{COMMAND} call kettu read_skill '{{\"name\":\"NAME\"}}'` to read a selected skill.")
    return note + "\n\n"


@asynccontextmanager
async def bridge(specs: dict[str, Any]):
    if not specs:
        yield None
        return

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            args = json.loads(await asyncio.wait_for(reader.readline(), 10))
            if isinstance(args, list):
                reply = await asyncio.to_thread(execute, specs, args)
                writer.write(json.dumps(reply).encode())
                await writer.drain()
        except (ValueError, OSError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    with tempfile.TemporaryDirectory(prefix="fh-mcp-") as folder:
        path = os.path.join(folder, "session.sock")
        async with await asyncio.start_unix_server(handle, path, limit=8 * 1024 * 1024):
            yield path
