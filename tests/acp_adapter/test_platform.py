from __future__ import annotations

import subprocess
from pathlib import Path

from freehand_acp import platform
from freehand_acp import paths


def test_async_process_options_isolate_posix_group(monkeypatch):
    monkeypatch.setattr(platform.osutil, "WINDOWS", False)
    assert platform.async_process_options() == {"start_new_session": True}


def test_async_process_options_hide_windows_children_and_optionally_group(monkeypatch):
    monkeypatch.setattr(platform.osutil, "WINDOWS", True)
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    assert platform.async_process_options() == {"creationflags": hidden}
    assert platform.async_process_options(process_group=True) == {"creationflags": group}


def test_kill_async_windows_child_uses_shared_process_tree_policy(monkeypatch):
    monkeypatch.setattr(platform.osutil, "WINDOWS", True)
    seen = []
    monkeypatch.setattr(platform.osutil, "kill_tree", seen.append)

    class Child:
        pid = 123
        returncode = None
        killed = False

        def kill(self):
            self.killed = True

    child = Child()
    platform.kill_process_tree(child)
    assert len(seen) == 1
    assert seen[0].pid == child.pid and seen[0].poll() is None
    seen[0].kill()
    assert child.killed


def test_wsl_unc_is_not_rewritten_for_native_windows(monkeypatch):
    monkeypatch.setattr(paths, "is_wsl", lambda: False)
    monkeypatch.setattr(paths.os, "name", "nt")
    raw = r"\\wsl.localhost\Ubuntu\home\me\project"
    assert paths.to_local_path(raw) == raw
    assert paths.to_local_path("file://wsl.localhost/Ubuntu/home/me/project") == (
        "//wsl.localhost/Ubuntu/home/me/project")


def test_windows_drive_file_uri_stays_a_windows_path(monkeypatch):
    monkeypatch.setattr(paths, "is_wsl", lambda: False)
    monkeypatch.setattr(paths.os, "name", "nt")
    assert paths.to_local_path("file:///D:/work/project") == "D:/work/project"


def test_command_finds_windows_freehand_executable(monkeypatch, tmp_path: Path):
    from freehand_acp import freehand

    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "freehand.exe").touch()
    from types import SimpleNamespace
    import os

    monkeypatch.setattr(freehand, "os", SimpleNamespace(name="nt", environ=os.environ, access=os.access))
    monkeypatch.setattr(freehand.sys, "executable", str(scripts / "python.exe"))
    assert freehand.command() == [str(scripts / "freehand.exe")]


def test_native_helper_uses_interpreters_python_for_sibling_console_script(monkeypatch, tmp_path: Path):
    from types import SimpleNamespace

    from freehand_acp import native

    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    executable = scripts / "freehand.exe"
    executable.touch()
    python = scripts / "python.exe"
    monkeypatch.setattr(native, "sys", SimpleNamespace(platform="win32", executable=str(python)))
    assert native.interpreter([str(executable)]) == [str(python)]


def test_freehand_run_uses_windows_break_event_for_cancel(monkeypatch):
    import asyncio
    import signal

    from freehand_acp import runner

    monkeypatch.setattr(platform.osutil, "WINDOWS", True)
    monkeypatch.setattr(signal, "CTRL_BREAK_EVENT", 1, raising=False)
    seen = []

    class Child:
        returncode = None

        def send_signal(self, value):
            seen.append(value)

        async def wait(self):
            return 0

    run = runner.FreehandRun([], ".", "")
    run.proc = Child()
    asyncio.run(run.cancel())
    assert seen == [1]
