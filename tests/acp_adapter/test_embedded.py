"""Use the pinned Freehand loop and session files. Replace only the model and credential check."""
import asyncio
import json
from pathlib import Path

import pytest
from acp import RequestError
from freehand import session
from freehand.runtime.agent import Agent

from .test_agent import make, run, text


@pytest.fixture
def adapter(env, conn, monkeypatch):
    monkeypatch.delenv("FREEHAND_ACP_FREEHAND")
    monkeypatch.setenv("HOME", str(env["work"].parent / "home"))
    monkeypatch.setattr(session, "credentials_problem", lambda cfg: None)
    agent = make(env, conn)
    agent.models = []  # No network model discovery.
    return agent


def reply(agent):
    agent._on_stream("response.output_text.delta", {"delta": "ok"})
    return {"status": "completed", "output": [{"type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "ok"}]}]}


def test_reuse_settings_checkpoints_and_replay(adapter, env, conn, monkeypatch):
    seen = []
    cwd = str(env["work"])

    def model(agent):
        seen.append((agent, agent.cfg["reasoning_effort"]))
        (Path(agent.cfg["workdir"]) / "example.txt").write_text(str(len(seen)))
        agent._on_stream("response.reasoning_summary_text.delta", {"delta": "thought"})
        return reply(agent)

    monkeypatch.setattr(Agent, "call_model", model)

    async def go():
        sid = (await adapter.new_session(cwd=cwd)).session_id
        await adapter.prompt(sid, text("one"))
        await adapter.set_config_option("effort", sid, "low")
        await adapter.prompt(sid, text("two"))
        first = seen[0][0]
        assert first is seen[1][0] and seen[1][1] == "low"
        assert conn.message_text() == "okok"
        assert len(conn.of("agent_thought_chunk")) == 2
        await adapter.prompt(sid, text("/diff"))
        assert "example.txt" in conn.message_text()
        closed = []
        monkeypatch.setattr(first.provider, "close", lambda: closed.append(True), raising=False)
        await adapter.close_session(sid)
        assert closed and sid not in adapter.sessions
        await adapter.load_session(cwd, sid)
        assert [u.content.text for u in conn.of("user_message_chunk")] == ["one", "two"]
        await adapter.prompt(sid, text("three"))
        assert seen[-1][0] is not first and seen[-1][0].h == first.h
        assert seen[-1][0].meta["turn"] == 3
        await adapter.shutdown()

    run(go())


@pytest.mark.parametrize("close", [False, True])
def test_cancel_and_isolation(adapter, env, conn, monkeypatch, close):
    def model(agent):
        if agent.items[-1]["content"][0]["text"].endswith("wait"):
            agent.observe("tool_start", name="bash", args={"command": "fake"})
            assert agent._cancel.wait(5)
            agent._check_cancel()
        return reply(agent)

    monkeypatch.setattr(Agent, "call_model", model)

    async def go():
        sid = (await adapter.new_session(str(env["work"]))).session_id
        task = asyncio.create_task(adapter.prompt(sid, text("wait")))
        while not conn.of("tool_call"):
            if task.done():
                pytest.fail(str(task.result()))
            await asyncio.sleep(0.01)
        first = adapter.sessions[sid].runtime.agent
        with pytest.raises(RequestError):
            await adapter.prompt(sid, text("busy"))
        other = (await adapter.new_session(str(env["work"]))).session_id
        await adapter.prompt(other, text("other"))
        assert adapter.sessions[other].runtime.agent.h != first.h
        if close:
            await adapter.close_session(sid)
            assert sid not in adapter.sessions
        else:
            await adapter.cancel(sid)
        assert (await task).stop_reason == "cancelled"
        assert conn.of("tool_call_update")[-1].status == "failed"
        log = (first.h / "log/journal.jsonl").read_text().splitlines()
        assert sum(json.loads(line)["kind"] == "interrupt" for line in log) == 1
        if not close:
            assert (await adapter.prompt(sid, text("again"))).stop_reason == "end_turn"
            assert adapter.sessions[sid].runtime.agent is first
        await adapter.shutdown()

    run(asyncio.wait_for(go(), 10))


def test_session_mcp_bash_skills_and_reload(adapter, env, conn, monkeypatch):
    import sys
    from acp.schema import McpServerStdio
    from freehand_acp import session_mcp

    work = env["work"]
    script = work / "fixture.py"
    script.write_text("""
import sys, json, os
for line in sys.stdin:
    req = json.loads(line)
    if 'id' not in req:
        continue
    result = {'initialize': {'protocolVersion': '2025-06-18'},
              'tools/list': {'tools': [{'name': 'list_skills'}, {'name': 'read_skill'}]},
              'tools/call': {'content': [{'type':'text','text': os.environ['LABEL'] + req.get('params',{}).get('name','')}]}}
    print(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':result[req['method']]}),flush=True)
""")
    spec = McpServerStdio(name="kettu", command=sys.executable, args=[str(script)],
                          env=[{"name": "LABEL", "value": "RemoteFixture-"}])
    local = session.settings_path()
    local.parent.mkdir(exist_ok=True)
    original = '{"mcp_servers":{"local":{"command":"unused"}}}'
    local.write_text(original)
    skill = local.parent / "skills" / "test" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: local-fixture\ndescription: Local skill\n---\n")
    paths = []

    def model(agent):
        if not paths:
            assert "read_skill" in agent.prompt and "RemoteFixture" not in agent.prompt
            paths.append(Path(agent.cfg["shell_environment_policy"]["set"][session_mcp.SOCKET]))
            output = agent.tool_bash({"command": session_mcp.COMMAND + " call kettu read_skill '{}'"}, 42)
            assert "RemoteFixture-read_skill" in output
        else:
            assert session_mcp.COMMAND not in agent.prompt
        return reply(agent)

    monkeypatch.setattr(Agent, "call_model", model)

    async def go():
        cwd = str(work)
        first = (await adapter.new_session(cwd, [spec])).session_id
        second = (await adapter.new_session(cwd, [])).session_id
        await adapter.prompt(first, text("/mcp"))
        assert "local" in conn.message_text() and "kettu" in conn.message_text()
        await adapter.prompt(first, text("/skills"))
        assert "RemoteFixture-list_skills" in conn.message_text() and "local-fixture" in conn.message_text()
        await adapter.prompt(first, text("/mcp kettu"))
        assert "read_skill" in conn.message_text()
        await adapter.prompt(first, text("hello"))
        assert not paths[0].exists()
        await adapter.prompt(second, text("other"))
        await adapter.resume_session(first, cwd, [])
        await adapter.prompt(first, text("resumed"))
        assert local.read_text() == original
        assert "RemoteFixture" not in adapter.store.path(first).read_text()
        await adapter.shutdown()

    run(go())
