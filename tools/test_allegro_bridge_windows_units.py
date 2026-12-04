"""Window arrangement helper with a simulated Win32 API.

ctypes is replaced by a small object graph so the branch logic can be tested on
any machine without touching a real desktop.
"""
import sys
from types import SimpleNamespace

import pytest

from src.adapters import allegro_bridge


class DWORD:
    def __init__(self):
        self.value = 0


class RECT:
    def __init__(self):
        self.left = self.top = self.right = self.bottom = 0


class Buffer:
    def __init__(self):
        self.value = ""


def fake_ctypes(pid, windows, titles, visible, spi_ok=True):
    state = {"moves": [], "shown": []}
    user32 = SimpleNamespace()

    def thread_pid(hwnd, pointer):
        pointer.value = pid if hwnd in windows else pid + 1

    def window_text(hwnd, buffer, length):
        buffer.value = titles.get(hwnd, "")

    def enum_windows(callback, lparam):
        for hwnd in windows:
            callback(hwnd, 0)
        return True

    def system_parameters(action, param, rect, flags):
        if not spi_ok:
            return 0
        rect.left, rect.top, rect.right, rect.bottom = 0, 0, 1000, 800
        return 1

    user32.GetWindowThreadProcessId = thread_pid
    user32.ShowWindow = lambda hwnd, command: state["shown"].append((hwnd, command))
    user32.MoveWindow = lambda hwnd, left, top, width, height, repaint: state["moves"].append(
        (hwnd, left, top, width, height, repaint))
    user32.GetAncestor = lambda hwnd, flags: 99
    user32.IsWindowVisible = lambda hwnd: visible.get(hwnd, False)
    user32.GetWindowTextW = window_text
    user32.EnumWindows = enum_windows
    user32.SystemParametersInfoW = system_parameters

    module = SimpleNamespace(
        windll=SimpleNamespace(user32=user32),
        POINTER=lambda kind: kind,
        byref=lambda value: value,
        create_unicode_buffer=lambda size: Buffer(),
        WINFUNCTYPE=lambda *args: (lambda function: function),
        c_int=int,
        c_void_p=object,
        wintypes=SimpleNamespace(HWND=int, DWORD=DWORD, BOOL=bool, UINT=int,
                                 LPWSTR=str, LPARAM=int, RECT=RECT),
    )
    return module, state


def install(monkeypatch, fake):
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    monkeypatch.setattr(allegro_bridge, "os", SimpleNamespace(name="nt"))


def test_non_windows_is_a_noop(monkeypatch):
    monkeypatch.setattr(allegro_bridge, "os", SimpleNamespace(name="posix"))
    assert allegro_bridge.arrange_editor(1, 2) is False


def test_no_matching_window_returns_false(monkeypatch):
    fake, _ = fake_ctypes(999, [10], {10: "Allegro PCB Editor"}, {10: True})
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is False


def test_other_process_windows_are_ignored(monkeypatch):
    fake, _ = fake_ctypes(1234, [10], {10: "Allegro PCB Editor"}, {10: True})
    fake.windll.user32.GetWindowThreadProcessId = lambda hwnd, pointer: setattr(pointer, "value", 999)
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is False


def test_window_without_editor_title_is_ignored(monkeypatch):
    fake, _ = fake_ctypes(1234, [10], {10: "Notepad"}, {10: True})
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is False


def test_screen_parameter_failure_returns_false(monkeypatch):
    fake, _ = fake_ctypes(1234, [10], {10: "OrCAD PCB Editor"}, {10: True}, spi_ok=False)
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is False


def test_matching_editor_is_tiled_next_to_the_workbench(monkeypatch):
    fake, state = fake_ctypes(1234, [10], {10: "Cadence Allegro PCB Editor"}, {10: True})
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is True
    assert state["moves"] == [
        (99, 0, 0, 500, 800, True),
        (10, 500, 0, 500, 800, True),
    ]
    assert state["shown"] == [(99, 9), (10, 9)]


def test_missing_ancestor_falls_back_to_supplied_handle(monkeypatch):
    fake, state = fake_ctypes(1234, [10], {10: "Allegro"}, {10: True})
    fake.windll.user32.GetAncestor = lambda hwnd, flags: 0
    install(monkeypatch, fake)
    assert allegro_bridge.arrange_editor(1234, 2) is True
    assert state["moves"][0][0] == 2
