"""Isolated parser workers: direct calls, worker payloads and pipe failures.

Subprocesses are replaced by small fakes so the error branches are deterministic
and no background process is left behind.
"""
import os

import pytest

from src.infrastructure import isolated
from src.infrastructure.isolated import _worker, isolated_call


class Send:
    def __init__(self):
        self.payload = None
        self.closed = False

    def send(self, payload):
        self.payload = payload

    def close(self):
        self.closed = True


class Receive:
    def __init__(self, ready=True, result=None):
        self.ready = ready
        self.result = result
        self.closed = False

    def poll(self, timeout):
        return self.ready

    def recv(self):
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result

    def close(self):
        self.closed = True


class Child:
    sentinel = "sentinel"

    def __init__(self, alive=True):
        self.alive = alive
        self.started = False
        self.terminated = False
        self.joined = None

    def start(self):
        self.started = True

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminated = True

    def join(self, timeout=None):
        self.joined = timeout


class Job:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Context:
    def __init__(self, receive, child):
        self.receive = receive
        self.child = child
        self.send = Send()
        self.target = None

    def Pipe(self, duplex=False):
        return self.receive, self.send

    def Process(self, target, args, daemon):
        self.target = target
        return self.child


def patch_pipe(monkeypatch, receive, child):
    context = Context(receive, child)
    monkeypatch.setattr(isolated.multiprocessing, "get_context", lambda name: context)
    monkeypatch.setattr(isolated, "OwnedJob", lambda *args, **kwargs: Job())
    monkeypatch.setattr(isolated.time, "monotonic", lambda: 0.0)
    return context


def test_direct_call_runs_in_process_and_checkpoints(monkeypatch):
    calls = []
    monkeypatch.setattr(isolated, "checkpoint", lambda: calls.append("check"))
    assert isolated_call("os.path", "join", ("a", "b")) == os.path.join("a", "b")
    assert calls == ["check", "check"]


def test_worker_sends_success_and_closes_pipe():
    send = Send()
    _worker(send, "os.path", "join", ("a", "b"), {})
    assert send.payload == (True, os.path.join("a", "b"))
    assert send.closed is True


def test_worker_sends_failure_text_and_falls_back_to_type_name(monkeypatch):
    send = Send()
    _worker(send, "os.path", "join", (), {"missing": True})
    assert send.payload[0] is False
    assert isinstance(send.payload[1], str) and send.payload[1]

    class Broken:
        @staticmethod
        def explode():
            raise RuntimeError()

    monkeypatch.setattr(isolated.importlib, "import_module", lambda name: Broken)
    send = Send()
    _worker(send, "anything", "explode", (), {})
    assert send.payload[0] is False
    assert send.payload[1].startswith("RuntimeError")


def test_forced_call_returns_child_value_and_terminates(monkeypatch):
    receive = Receive(ready=True, result=(True, 7))
    child = Child(alive=True)
    patch_pipe(monkeypatch, receive, child)
    assert isolated_call("os", "getcwd", force=True) == 7
    assert receive.closed is True
    assert child.terminated is True and child.joined == 10


def test_forced_call_reports_abnormal_exit(monkeypatch):
    receive = Receive(ready=False)
    child = Child(alive=False)
    patch_pipe(monkeypatch, receive, child)
    with pytest.raises(ValueError, match="异常退出"):
        isolated_call("os", "getcwd", timeout=5, force=True)
    assert receive.closed is True


def test_forced_call_reports_eof(monkeypatch):
    receive = Receive(ready=True, result=EOFError())
    child = Child(alive=False)
    patch_pipe(monkeypatch, receive, child)
    with pytest.raises(ValueError, match="返回结果前退出"):
        isolated_call("os", "getcwd", force=True)


def test_forced_call_propagates_child_failure(monkeypatch):
    receive = Receive(ready=True, result=(False, "boom"))
    child = Child(alive=False)
    patch_pipe(monkeypatch, receive, child)
    with pytest.raises(ValueError, match="boom"):
        isolated_call("os", "getcwd", force=True)
