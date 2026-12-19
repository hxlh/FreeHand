#!/usr/bin/env python3
"""Example PromptFilter hook for clients that send context as separate leading text blocks.

The adapter deliberately does not know which ACP client added a context block. Copy or replace this policy for the
client in use. It reads one JSON object from stdin and writes {"prompt": "..."} to stdout.
"""
import json
import re
import sys

_TAG = re.compile(r"<!--.*?-->|</?([A-Za-z][A-Za-z0-9_.:-]*)(?:\s[^<>]*?)?/?>", re.DOTALL)


def _block_end(text: str, start: int) -> int | None:
    match = _TAG.match(text, start)
    if not match or match.group(1) is None or match.group(0).startswith("</"):
        return None
    if match.group(0).rstrip().endswith("/>"):
        return match.end()
    stack = [match.group(1).lower()]
    pos = match.end()
    while stack:
        match = _TAG.search(text, pos)
        if not match:
            return None
        token = match.group(0)
        name = match.group(1)
        if name is not None:
            name = name.lower()
            if token.startswith("</"):
                if name != stack[-1]:
                    return None
                stack.pop()
            elif not token.rstrip().endswith("/>"):
                stack.append(name)
        pos = match.end()
    return pos


def _context_block(value: str) -> bool:
    # This convention is not an origin marker; do not strip markup embedded in user prose.
    if not value.replace("\r\n", "\n").endswith("\n\n"):
        return False
    value = value.strip()
    pos = 0
    while pos < len(value):
        end = _block_end(value, pos)
        if end is None:
            return False
        pos = end
        while pos < len(value) and value[pos].isspace():
            pos += 1
    return bool(value)


def filter_prompt(parts: list[str]) -> str:
    for i, part in enumerate(parts):
        if part.strip() and not _context_block(part):
            return "".join(parts[i:]).strip()
    return ""


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    print(json.dumps({"prompt": filter_prompt(payload["text_blocks"])}, ensure_ascii=False))
