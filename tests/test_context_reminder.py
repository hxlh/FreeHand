"""Context reminders use the normal request, never the summary request."""
import json

import pytest

from fakes import FakeResponses, call, say
from freehand.runtime import compaction, context_reminder as r
from test_compaction import agent


@pytest.fixture(autouse=True)
def isolate_reminder_settings(monkeypatch):
    for key in ('REMINDER', 'WARNING_RATIO', 'CRITICAL_RATIO'):
        monkeypatch.delenv('FREEHAND_CONTEXT_' + key, raising=False)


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
        assert ('[harness] Context running low.' in sent) == active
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
        assert '[harness] Context running low.' not in str(server.requests[0]['input'])
        assert '[harness] Context running low.' in str(server.requests[1]['input'])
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


@pytest.mark.parametrize('allow,again', [(False, False), (True, False), (True, True)])
def test_critical_before_overflow_fallback(tmp_path, allow, again):
    a, mod = agent(tmp_path, context_window=300000, context_reminder={'enabled': True},
                   compaction={'enabled': False, 'fallback_on_threshold': False, 'fallback_on_overflow': allow})
    a.meta['compaction_usage'] = {**compaction.usage_checkpoint(a), 'tokens': 294000}
    seen = []

    def respond():
        seen.append(a._compacting)
        if len(seen) == 1:
            assert '[harness] Context running low.' in str(a.items[-1])
        if not a._compacting and (len(seen) == 1 or again):
            raise mod.ModelError(400, 'prompt is too long')
        return {'status': 'completed', 'output': [say('checkpoint' if a._compacting else 'done')],
                'usage': {'input_tokens': 100, 'output_tokens': 20}}

    a.call_model = respond
    status, _ = a.run_turn(interactive=True)
    assert status == ('replied' if allow and not again else 'context_full')
    assert seen == ([False, True, False] if allow else [False])


@pytest.mark.parametrize('key', ['fallback_on_threshold', 'fallback_on_overflow'])
def test_fallback_flags_are_boolean(key):
    assert compaction.settings({})[key] is True
    with pytest.raises(ValueError, match=key):
        compaction.validate({key: 1})


def test_reminder_only_reports_usage_and_quotes_official_guidance():
    assert r.note(272542, 300000, 'transcript.json') == (
        '[harness] Context running low. Consider editing transcript.json.\n\n'
        'Estimated input: 272,542 / 300,000 tokens (90.8%); 27,458 remaining.\n\n'
        'You can edit it to remove, shorten or reorganize anything; '
        'if the file changes, your version is what gets sent next.\n\n'
        'Good context management should reduce overhead and remove irrelevant information '
        'from the context so you can stay more focused and do better work.')
