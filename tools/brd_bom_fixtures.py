"""Synthetic hash bindings for unit tests; not real BRD parsing evidence."""
from src.brd_input import content_sha256


def bound_design(folder, components, **native_values):
    board = folder / "synthetic_inventory.brd"
    if not board.exists():
        board.write_bytes(b"SYNTHETIC HASH BINDING ONLY - NOT A CAD DESIGN")
    digest = content_sha256(board)
    native = dict(components=components, components_complete=True, source_brd_sha256=digest,
                  source_brd=str(board), source="synthetic BRD inventory unit fixture")
    native.update(native_values)
    return dict(_input_brd=str(board), _brd_sha256=digest, _native_payload=native)
