"""Owned child process lifecycle; never stops a user's unrelated CAD process."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.windows_job import OwnedJob


def stop_process_tree(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=15)
    else:
        process.kill()
    process.wait(timeout=15)


def run_owned(command, directory, timeout, environment=None):
    checkpoint()
    # Drain to disk rather than unbounded PIPE buffers; return bounded log tail.
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, cwd=directory, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        job = None
        try:
            if os.name == "nt":
                job = OwnedJob(process._handle)
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                checkpoint()
                if time.monotonic() > deadline:
                    raise TimeoutError(f"原生导出超过 {timeout}s，本次进程树已停止")
                if log.tell() > 16 * 1024 * 1024:
                    raise ValueError("导出日志超过16MiB预算，停止本次进程")
                time.sleep(.05)
            checkpoint()
            log.seek(0, 2)
            size = log.tell()
            log.seek(max(0, size - 1024 * 1024))
            text = log.read().decode("utf-8", "replace")
            Path(directory, "export_process.log").write_text(text, encoding="utf-8")
            return process.returncode, text
        finally:
            if job:
                job.close()
            stop_process_tree(process)
