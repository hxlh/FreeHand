"""Context reminders use the normal request, never the summary request."""
import json

import pytest

from fakes import FakeResponses, call, say
from freehand.runtime import compaction, context_reminder as r
from test_compaction import agent


def test_thresholds_cooldown_and_reset():
    meta = {}

    def check(turn, tokens):
        meta['turn'] = turn
        return r.level(r.DEFAULTS, meta, tokens, 300000)

    assert check(1, 269999) is None
    assert check(2, 270000) == 'warning'
    assert check(3, 293999) is None
    assert check(4, 294000) == 'critical'
    assert check(5, 299999) == 'critical'
    assert check(7, 270000) == 'warning'
    assert check(8, 200000) is None
    assert check(9, 270000) == 'warning'


@pytest.mark.parametrize('bad', [{'warning_ratio': 0.99}, {'repeat_interval': True}, {'enabled': 1},
                                 {'reset_ratio': 0.6}, {'critical_ratio': 1}, {'unknown': True}])
def test_validation(bad):
    with pytest.raises(ValueError):
        r.validate(bad)


def test_override(monkeypatch):
    monkeypatch.setenv('FREEHAND_CONTEXT_REMINDER', '1')
    monkeypatch.setenv('FREEHAND_CONTEXT_CRITICAL_RATIO', '0.97')
    opts = r.settings({'warning_ratio': None, 'enabled': False})
    assert opts['enabled']
    assert r.level(opts, {'turn': 1}, 96, 100) is None
    assert r.level(opts, {'turn': 2}, 97, 100) == 'critical'


@pytest.mark.parametrize('enabled,known', [(True, True), (True, False), (False, True)])
def test_normal_call(tmp_path, enabled, known):
    server = FakeResponses([[say('done')]])
    try:
        a, _ = agent(tmp_path, server.url, context_reminder={'enabled': enabled},
                     compaction={'enabled': False, 'reserve_tokens': 1})
        a.cfg['context_window'] = compaction.context_tokens(a) + 10 if known else None
        assert a.run_turn(interactive=True) == ('replied', 'done')
        assert len(server.requests) == 1
        sent = str(server.requests[0]['input'])
        active = enabled and known
        assert ('CRITICAL:' in sent) == active
        assert ('compaction_usage' in a.meta) == active
        if active:
            assert str(a.h / 'transcript.json') in sent
            records = map(json.loads, (a.log_dir / 'journal.jsonl').read_text().splitlines())
            assert [e['level'] for e in records if e['kind'] == 'context_reminder'] == ['critical']
    finally:
        server.close()


def test_tool_loop(tmp_path, monkeypatch):
    server = FakeResponses([[call('bash', 1, command='echo hello')], [say('done')]])
    try:
        a, mod = agent(tmp_path, server.url, context_reminder={'enabled': True}, context_window=300000,
                       compaction={'enabled': False, 'reserve_tokens': 1000})
        monkeypatch.setattr(mod._compaction, 'context_tokens', lambda a: 294000 if a.meta['model_calls'] else 1000)
        assert a.run_turn(interactive=True) == ('replied', 'done')
        assert 'CRITICAL:' not in str(server.requests[0]['input'])
        assert 'CRITICAL:' in str(server.requests[1]['input'])
    finally:
        server.close()


def test_fallback_before_reminder(tmp_path):
    server = FakeResponses([[say('checkpoint')], [say('done')]])
    try:
        a, _ = agent(tmp_path, server.url, context_reminder={'enabled': True}, compaction={'enabled': False})
        a.cfg["context_window"] = 300000
        a.meta["compaction_usage"] = {**compaction.usage_checkpoint(a), "tokens": 294000}
        assert a.run_turn(interactive=True) == ('replied', 'done')
        assert len(server.requests) == 2
        assert 'Estimated input:' not in str(server.requests)
    finally:
        server.close()
