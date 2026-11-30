"""Exclusive publication; roll back only files created by this operation."""
import os
from pathlib import Path
from shutil import copyfileobj


def publish_files(pairs, copier=copyfileobj):
    from src.infrastructure.cancellation import checkpoint
    committed, outputs = [], []
    try:
        for source, destination in pairs:
            checkpoint()
            source, destination = Path(source), Path(destination)
            try:
                with destination.open("xb") as out:
                    stat = os.fstat(out.fileno())
                    committed.append((destination, stat.st_dev, stat.st_ino))
                    with source.open("rb") as stream:
                        if copier is copyfileobj:
                            while True:
                                checkpoint()
                                block = stream.read(1024 * 1024)
                                if not block:
                                    break
                                out.write(block)
                        else:
                            copier(stream, out, length=1024 * 1024)
                outputs.append(str(destination))
                checkpoint()
            except FileExistsError as exc:
                raise FileExistsError(f"报告目标在导出期间出现，未覆盖：{destination}") from exc
    except BaseException:
        for destination, device, inode in reversed(committed):
            try:
                stat = destination.stat()
                if stat.st_dev == device and stat.st_ino == inode:
                    destination.unlink()
            except OSError:
                # Never delete a competing writer's replacement on rollback.
                continue
        raise
    return outputs
