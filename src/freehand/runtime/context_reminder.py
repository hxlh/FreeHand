"""Optional context pressure notes for normal model calls, independent of automatic summaries."""
from __future__ import annotations

import os
from typing import Any

DEFAULTS = dict(enabled=False, warning_ratio=0.90, critical_ratio=0.98, reset_ratio=0.85,
                repeat_interval=5, target_ratio=0.70)


def validate(value: Any) -> dict[str, Any]:
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - set(DEFAULTS):
        raise ValueError("context_reminder must be an object with known keys")
    opts = {**DEFAULTS, **value}
    if type(opts['enabled']) is not bool:
        raise ValueError("context_reminder.enabled must be a boolean")
    if type(opts['repeat_interval']) is not int or opts['repeat_interval'] < 1:
        raise ValueError("context_reminder.repeat_interval must be a positive integer")
    ratios = [opts['target_ratio'], opts['reset_ratio']]
    if opts['warning_ratio'] is not None:
        ratios.append(opts['warning_ratio'])
    ratios.append(opts['critical_ratio'])
    if not all(type(x) in (int, float) and 0 < x < 1 for x in ratios) or ratios != sorted(set(ratios)):
        raise ValueError("context_reminder requires 0 < target < reset < warning (if set) < critical < 1")
    return opts


def settings(value: Any) -> dict[str, Any]:
    opts = validate(value)
    flag = os.getenv('FREEHAND_CONTEXT_REMINDER')
    if flag is not None:
        if flag not in ('0', '1'):
            raise ValueError('FREEHAND_CONTEXT_REMINDER must be 0 or 1')
        opts['enabled'] = flag == '1'
    for key in ('warning_ratio', 'critical_ratio'):
        name = 'FREEHAND_CONTEXT_' + key.upper()
        if name in os.environ:
            try:
                opts[key] = float(os.environ[name])
            except ValueError:
                raise ValueError(f'{name} must be a ratio') from None
    return validate(opts)


def level(opts: dict[str, Any], meta: dict[str, Any], tokens: int, window: int) -> str | None:
    ratio = tokens / window
    if ratio < opts['reset_ratio']:
        meta.pop('context_warning_turn', None)
    if ratio >= opts['critical_ratio']:
        return 'critical'
    warning = opts['warning_ratio']
    last = meta.get('context_warning_turn')
    if warning is not None and ratio >= warning and (last is None or meta['turn'] - last >= opts['repeat_interval']):
        meta['context_warning_turn'] = meta['turn']
        return 'warning'
    return None


def note(level: str, tokens: int, window: int, path: str, target: float) -> str:
    action = ('CRITICAL: Before continuing, immediately reduce context by editing' if level == 'critical'
              else 'Context running low. Consider editing')
    return (f'[harness] {action} {path}. Estimated input: {tokens:,} / {window:,} tokens ({tokens / window:.1%}); '
            f'{max(0, window - tokens):,} remaining. Aim below {target:.0%}. Summarize older history and remove '
            'redundant tool outputs. Preserve active instructions, decisions, progress, pending work and paired '
            'tool calls/results. Avoid printing the entire transcript. Resume the original task after editing.')
