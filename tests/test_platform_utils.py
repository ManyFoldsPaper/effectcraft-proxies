"""Real per-platform checks: these run on the actual OS in CI."""

import sys

from effectcraft_proxies import platform_utils as pu


def test_effectcraft_running_returns_bool():
    """Runs tasklist/pgrep//proc for real on each runner."""
    value = pu.effectcraft_running()
    assert isinstance(value, bool)


def test_open_folder_linux(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(pu.subprocess, "Popen", lambda args: calls.append(args))
    pu.open_folder("/tmp/example")
    assert calls == [["xdg-open", "/tmp/example"]]


def test_open_folder_macos(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(pu.subprocess, "Popen", lambda args: calls.append(args))
    pu.open_folder("/tmp/example")
    assert calls == [["open", "/tmp/example"]]


def test_open_folder_windows(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(pu.os, "startfile", lambda path: calls.append(path), raising=False)
    pu.open_folder("C:/example")
    assert calls == ["C:/example"]


def test_cmdline_of_a_missing_pid_is_empty():
    assert pu._cmdline("definitely-not-a-pid") == ""
