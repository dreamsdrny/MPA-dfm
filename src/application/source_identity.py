"""Stable manufacturing input/coordinate identities, separate from display labels."""
import hashlib
from pathlib import Path


def register_geometry(result, root, kind, rows):
    normalized = str(Path(root).resolve()).casefold() if root else ""
    identity = "source-" + hashlib.sha256((kind + "\0" + normalized).encode()).hexdigest()[:24]
    registry = result.setdefault("geometry_sources", {})
    registry[identity] = dict(source_id=identity, coordinate_frame_id=identity, path=str(root), kind=kind)
    for row in rows:
        row["source_id"] = identity
        row["coordinate_frame_id"] = identity
    if kind == "gerber":
        result.setdefault("primary_gerber_source_id", identity)
    elif kind == "odb":
        result["primary_odb_source_id"] = identity
    return identity


def merge_geometry_sources(target, source):
    target.setdefault("geometry_sources", {}).update(source.get("geometry_sources", {}))
    for key in ("primary_gerber_source_id", "primary_odb_source_id"):
        if source.get(key):
            target.setdefault(key, source[key])
