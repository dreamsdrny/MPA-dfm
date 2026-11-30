"""Per-task cancellation/expiry scope, independent of Tk and of other sessions."""
from contextlib import contextmanager
from datetime import date
import threading

_local = threading.local()


class TaskCancelled(BaseException):
    """Must escape ordinary per-file 'except Exception' recovery paths."""


class CancellationToken:
    def __init__(self, expires=None):
        self.event = threading.Event()
        self.expires = expires

    def cancel(self):
        self.event.set()

    def check(self):
        if self.event.is_set():
            raise TaskCancelled("任务已取消；未发布结果")
        if self.expires and date.today() > date.fromisoformat(self.expires):
            raise TaskCancelled("授权已到期；停止任务且不发布结果")


def checkpoint():
    token = getattr(_local, "token", None)
    if token:
        token.check()


def current_token():
    return getattr(_local, "token", None)


@contextmanager
def task_scope(token):
    previous = current_token()
    _local.token = token
    try:
        checkpoint()
        yield
        checkpoint()
    finally:
        _local.token = previous
