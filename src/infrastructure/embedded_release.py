"""Signed license/release trailer inside the EXE, without a self-hash cycle.

The signature binds the license and metadata to the SHA-256 of every executable
byte before this trailer. Length/magic are fixed at EOF; missing, extra, swapped
or modified bytes fail closed. Private signing keys are never bundled.
"""
import hashlib
import json
import struct
from pathlib import Path

from src.infrastructure.integrity import IntegrityError, canonical

MAGIC = b"MPADFM_SIGNED_RELEASE_V1\x00"
MAX_TRAILER = 1024 * 1024
FOOTER_SIZE = 8 + len(MAGIC)


def prefix_sha256(path, length):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        remaining = length
        while remaining:
            chunk = handle.read(min(1024 * 1024, remaining))
            if not chunk:
                raise IntegrityError("内置授权程序长度不正确")
            digest.update(chunk)
            remaining -= len(chunk)
    return digest.hexdigest()


def read_embedded_release(path):
    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size < FOOTER_SIZE:
            raise IntegrityError("缺少内置授权 / Embedded authorization missing")
        handle.seek(-FOOTER_SIZE, 2)
        footer = handle.read(FOOTER_SIZE)
        if footer[8:] != MAGIC:
            raise IntegrityError("缺少内置授权或程序尾部被修改 / Embedded authorization missing or changed")
        length = struct.unpack("<Q", footer[:8])[0]
        if not 0 < length <= MAX_TRAILER or length + FOOTER_SIZE >= size:
            raise IntegrityError("内置授权长度无效")
        prefix_size = size - FOOTER_SIZE - length
        handle.seek(prefix_size)
        try:
            doc = json.loads(handle.read(length).decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise IntegrityError("内置授权无法解析") from exc
    if not isinstance(doc, dict):
        raise IntegrityError("内置授权格式无效")
    return doc, prefix_sha256(path, prefix_size), prefix_size


def append_embedded_release(path, document):
    """Issuer-only caller supplies a signed envelope; never overwrites old files."""
    data = canonical(document)
    if not 0 < len(data) <= MAX_TRAILER:
        raise ValueError("内置发行信息超出限制")
    with Path(path).open("ab") as handle:
        handle.write(data)
        handle.write(struct.pack("<Q", len(data)))
        handle.write(MAGIC)
