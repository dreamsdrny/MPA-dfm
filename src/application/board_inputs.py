"""UI-facing board version and import contracts; no widget dependencies."""
from src.application.pcb_analysis import import_brd
from src.adapters.readers import read_brd_import as extract_brd_design
from src.brd_input import (brd_signature, canonical_brd_path, content_sha256,
                           require_brd_signature, validate_brd_info)

__all__ = ["brd_signature", "canonical_brd_path", "content_sha256", "extract_brd_design",
           "import_brd", "require_brd_signature", "validate_brd_info", "prepare_deferred_geometry"]


def prepare_deferred_geometry(path, design):
    """Execute heavy snapshot checks only after Run; preserve confirmed inputs."""
    from copy import deepcopy
    from src.adapters.readers import read_brd_design
    from src.domain.pcb_inputs import brd_design_values
    from src.infrastructure.snapshots import capture_sources, verify_sources
    sources = capture_sources([path])
    if design.get("_brd_sha256") != sources[0]["sha256"]:
        raise ValueError("BRD 已变化，请重新导入后执行")
    info = read_brd_design(path)
    validate_brd_info(info)
    values, origins = brd_design_values(info)
    actual = deepcopy(design)
    manual = set(design.get("_manual_fields", []))
    for key in ("board_size_x", "board_size_y", "silkscreen_width", "silkscreen_to_outline",
                "test_pad_diameter", "copper_to_edge_inner", "copper_to_edge_outer"):
        if key in values and key not in manual:
            actual[key] = values[key]
            actual.setdefault("_sources", {})[key] = origins[key]
    if "board_size_x" in actual and "board_size_y" in actual:
        actual["board_size"] = [actual.pop("board_size_x"), actual.pop("board_size_y")]
    for key in ("pad_metrics", "silkscreen", "silkscreen_to_outline", "pads", "test_points", "silk_to_component"):
        actual["_" + key] = deepcopy(info.get(key) or {})
    actual["_warnings"] = list(info.get("warnings", []))
    verify_sources(sources)
    return actual
