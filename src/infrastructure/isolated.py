"""Bounded parser/GEOS children for packaged background workers."""
import importlib
import multiprocessing
import sys
import time

from src.infrastructure.cancellation import checkpoint, current_token, CancellationToken, task_scope
from src.infrastructure.windows_job import OwnedJob


def _worker(send, module, name, args, kwargs, isolate_nested=False):
    try:
        token=CancellationToken()
        token.isolate_parsers=isolate_nested
        with task_scope(token):
            value = getattr(importlib.import_module(module), name)(*args, **kwargs)
        send.send((True, value))
    except BaseException as exc:
        send.send((False, str(exc) or type(exc).__name__+"：解析资源不足或异常，检查未完成"))
    finally:
        send.close()


def isolated_call(module, name, args=(), kwargs=None, timeout=90, force=False):
    # Unit-level calls remain directly testable; packaged UI workers always
    # isolate parsing so cancellation can terminate a stalled native GEOS call.
    token=current_token()
    if not force and (token is None or not getattr(sys,"frozen",False) and not getattr(token,"isolate_parsers",False)):
        checkpoint()
        value = getattr(importlib.import_module(module), name)(*args, **(kwargs or {}))
        checkpoint()
        return value
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    # Nested parser/GEOS stages need their own killable deadline. A daemon cannot
    # own children; the Windows job kills this entire owned tree on outer expiry.
    child = ctx.Process(target=_worker, args=(send, module, name, args, kwargs or {}, True), daemon=False)
    child.start()
    send.close()
    job = None
    try:
        if sys.platform == "win32":
            job = OwnedJob(child.sentinel, memory_mb=1536)
        deadline = time.monotonic() + timeout
        while not receive.poll(.05):
            checkpoint()
            if time.monotonic() > deadline:
                raise ValueError(f"解析超过 {timeout}s 预算，子进程已终止；检查未完成")
            if not child.is_alive():
                raise ValueError("解析子进程异常退出，检查未完成")
        try:ok, value = receive.recv()
        except (EOFError,OSError) as exc:
            raise ValueError("解析子进程在返回结果前退出，可能触及内存限制；检查未完成") from exc
        checkpoint()
        if time.monotonic() > deadline:
            raise ValueError(f"解析超过 {timeout}s 预算，子进程已终止；检查未完成")
        if not ok:
            raise ValueError(value)
        return value
    finally:
        receive.close()
        if job:
            job.close()
        if child.is_alive():
            child.terminate()
        child.join(timeout=10)
