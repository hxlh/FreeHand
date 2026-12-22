"""Windows-aware process helpers for the ACP adapter."""
from __future__ import annotations

import subprocess
from typing import Any

from freehand.runtime import osutil

_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200


def async_process_options(*, process_group: bool = False) -> dict[str, Any]:
    """Hide ACP child consoles on Windows; isolate child groups on POSIX for cancellation."""
    if not osutil.WINDOWS:
        return {"start_new_session": True}
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", _CREATE_NEW_PROCESS_GROUP) if process_group else (
        getattr(subprocess, "CREATE_NO_WINDOW", _CREATE_NO_WINDOW))
    return {"creationflags": flags}


def kill_process_tree(proc: Any) -> None:
    """Use Freehand's process-tree policy for an asyncio child process."""
    if not osutil.WINDOWS:
        osutil.kill_tree(proc)
        return

    class AsyncProcess:
        pid = proc.pid

        @staticmethod
        def poll() -> int | None:
            return proc.returncode

        @staticmethod
        def kill() -> None:
            proc.kill()

    osutil.kill_tree(AsyncProcess())
