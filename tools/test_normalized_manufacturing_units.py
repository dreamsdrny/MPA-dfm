"""Normalized IPC/ODB layout scanning: role mapping, policy validation, budgets.

Geometry is synthetic.  The heavy layout checks are replaced by a small fake so
the assertions target the adapter contract: which films become which roles,
which per-object policies are accepted, and when an unfinished scan is raised.
"""
from pathlib import Path

import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

from src.adapters import normalized_manufacturing as normalized
from src.domain.layout_geometry import ScanBudgetExceeded


def wkb(geometry):
    return geometry.wkb_hex


def base_layout(tmp_path, name="job.ipc2581"):
    return {
        "films": [],
        "holes": [],
        "source_path": str(tmp_path / name),
        "format": "ipc2581",
        "profile": {"status": "missing"},
        "copper_layer_count": 2,
    }


def fake_scan(monkeypatch):
    seen = {}

    def scan(folder, films, nets, copper_checks, mask_checks, outline, capability,
             layers, options, limits, drills=None, object_rule_bundle=None, design_rule_bundle=None):
        seen.update(folder=folder, films=films, copper=copper_checks, mask=mask_checks,
                    outline=outline, drills=drills, options=options, limits=limits)
        return {"checks": [], "coverage": {"complete": False}}

    monkeypatch.setattr(normalized, "scan_layout_checks", scan)
    return seen


def film(name, role, side=None, index=None, status="parsed", **extra):
    row = {"name": name, "role": role, "source": name + ".gbr", "status": status,
           "geometry_wkb": wkb(box(0, 0, 5, 5)), "records": []}
    if side is not None:
        row["side"] = side
    if index is not None:
        row["copper_index"] = index
    row.update(extra)
    return row


def capability():
    return {
        "trace": {"min_line_spacing_by_copper": [
            {"copper_min_um": 0, "copper_max_um": 100, "line_um": 100, "space_um": 100}]},
        "solder_mask": {"min_bridge_single": {"value": 0.1, "unit": "mm"}},
        "silkscreen": {
            "min_line_width": {"value": 0.1, "unit": "mm"},
            "min_to_solder_mask": {"value": 0.1, "unit": "mm"},
            "min_to_outline": {"value": 0.1, "unit": "mm"},
        },
    }


def test_films_are_mapped_to_roles_and_duplicates_rejected(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    monkeypatch.setattr(normalized, "surviving_features", lambda source: [])
    layout = base_layout(tmp_path)
    layout["profile"] = {"status": "parsed", "geometry_wkb": wkb(box(-1, -1, 6, 6))}
    layout["films"] = [
        film("top", "copper", index=1),
        film("bottom", "copper", index=2),
        film("inner", "copper", index=3),
        film("mask", "mask", side="TOP"),
        film("paste", "paste", side="BOTTOM"),
        film("silk", "silkscreen", side="TOP"),
        film("cover", "coverlay", side="TOP"),
        film("odd", "unknown"),
        {"name": "broken", "role": "copper", "source": "b.gbr", "status": "unsupported"},
    ]
    result = normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35},
                                              capability(), {})
    roles = [row["role"] for row in result["films"]]
    assert roles == ["copper_top", "copper_bottom", "copper_L3", "mask_top",
                     "paste_bottom", "silkscreen_top", "coverlay_top", "unknown"]
    assert result["copper_layer_checks"][0]["layer"] == "copper_top"
    assert result["copper_layer_checks"][0]["width_limit_mm"] == 0.1
    assert result["mask_bridge_checks"][0]["layer"] == "mask_top"
    assert result["source_label"] == "IPC-2581"
    assert seen["outline"].geom_type == "Polygon"

    layout["films"] = [film("a", "copper", index=1), film("b", "copper", index=1)]
    with pytest.raises(ValueError, match="同一制造角色"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {}, {})


def test_mask_without_side_is_skipped(tmp_path, monkeypatch):
    fake_scan(monkeypatch)
    monkeypatch.setattr(normalized, "surviving_features", lambda source: [])
    layout = base_layout(tmp_path)
    layout["films"] = [film("mask", "mask")]
    result = normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {}, {})
    assert result["films"] == []


def test_ipc_holes_accept_explicit_policy(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["holes"] = [{"id": "h1", "plated": True, "geometry_wkb": wkb(Point(2, 2))}]
    result = normalized.scan_normalized_layout(
        layout, {"layer_count": 2, "copper_um": 35}, {},
        {"hole_attributes": {"h1": {"process": "laser", "plated": True}}})
    hole = seen["drills"][0]["holes"][0]
    assert hole["id"] == "h1" and hole["process"] == "laser"
    assert hole["index"] == 0 and hole["alignment_confirmed"] is True
    assert result["parsed_layers"] == []


def test_odb_holes_are_rebuilt_from_process_inputs(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    layout = base_layout(tmp_path, "job.tgz")
    layout["format"] = "odb"
    monkeypatch.setattr("src.adapters.hole_process_inputs.odb_process_inputs",
                        lambda path, data, options: ([{"id": "o1", "plated": True}], None, None, None))
    normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {}, {})
    hole = seen["drills"][0]["holes"][0]
    assert hole["id"] == "o1" and hole["process"] is None
    assert hole["index"] == 0


@pytest.mark.parametrize("options,message", [
    ({"hole_attributes": []}, "hole_attributes"),
    ({"hole_attributes": {"h1": {"x_mm": 1}}}, "逐孔策略不能改写"),
    ({"pad_policies": []}, "pad_policies"),
    ({"pad_policies": {"R1.1": {"width": 1}}}, "pad_policies"),
    ({"trace_policies": []}, "trace_policies"),
    ({"trace_policies": {"x": {"light": True}}}, "trace_policies"),
])
def test_policy_shape_validation(tmp_path, monkeypatch, options, message):
    fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    with pytest.raises(ValueError, match=message):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {}, options)


def test_hole_policy_conflicts_and_types(tmp_path, monkeypatch):
    fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["holes"] = [{"id": "h1", "plated": True, "geometry_wkb": wkb(Point(2, 2))}]
    with pytest.raises(ValueError, match="镀覆策略与原始文件声明冲突"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"hole_attributes": {"h1": {"plated": False}}})

    layout["holes"] = [{"id": "h1", "geometry_wkb": wkb(Point(2, 2))}]
    with pytest.raises(ValueError, match="孔工艺仅允许"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"hole_attributes": {"h1": {"process": "plasma"}}})

    with pytest.raises(ValueError, match="孔镀覆属性必须是布尔"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"hole_attributes": {"h1": {"plated": "YES"}}})

    with pytest.raises(ValueError, match="未命中原始孔ID"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"hole_attributes": {"zz": {"process": "laser"}}})


def test_pads_traces_and_explicit_object_policies(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["films"] = [film("copper", "copper", index=1)]
    pad_shape = box(1, 1, 2, 2)
    trace_shape = box(3, 3, 4, 4)
    records = [
        ({"index": 0, "refdes": "R1", "pin": "1", "polarity": "P", "net": "GND"}, pad_shape),
        ({"index": 1, "refdes": "R2", "width_mm": 0.1, "geometry_wkb": wkb(trace_shape)}, trace_shape),
        ({"index": 2, "refdes": "R3", "pin": "1", "polarity": "P"}, LineString([(0, 0), (1, 1)])),
    ]
    monkeypatch.setattr(normalized, "surviving_features", lambda source: records)
    result = normalized.scan_normalized_layout(
        layout, {"layer_count": 2, "copper_um": 35}, {},
        {"pad_policies": {"R1.1": {"mask_required": True, "smd": True, "coverlay_open_required": False}},
         "trace_policies": {"copper:1:0": {"coverlay_open_required": True}}})
    pads = seen["options"]["pad_geometry"]["pads"]
    traces = seen["options"]["trace_geometry"]["traces"]
    assert pads[0]["id"] == "R1.1" and pads[0]["mask_required"] is True
    assert traces[0]["id"] == "copper:1:0" and traces[0]["coverlay_open_required"] is True
    assert result["geometry_complete"] is False


def test_pad_policy_value_and_miss_validation(tmp_path, monkeypatch):
    fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["films"] = [film("copper", "copper", index=1)]
    records = [({"index": 0, "refdes": "R1", "pin": "1", "polarity": "P"},
                box(1, 1, 2, 2))]
    monkeypatch.setattr(normalized, "surviving_features", lambda source: records)

    with pytest.raises(ValueError, match="必须使用明确布尔"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"pad_policies": {"R1.1": {"smd": "yes"}}})
    with pytest.raises(ValueError, match="未知焊盘阻焊策略"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"pad_policies": {"R1.1": {"mask_policy": "maybe"}}})
    with pytest.raises(ValueError, match="未命中原始引脚身份"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {},
                                          {"pad_policies": {"R9.1": {"smd": True}}})


def test_pad_with_inner_hole_is_not_projected(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["films"] = [film("copper", "copper", index=1)]
    ring = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)],
                   [[(1, 1), (1, 2), (2, 2), (2, 1)]])
    monkeypatch.setattr(normalized, "surviving_features",
                        lambda source: [({"index": 0, "refdes": "R1", "pin": "1", "polarity": "P"}, ring)])
    normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, {}, {})
    assert seen["options"]["pad_geometry"]["pads"] == []


def test_silkscreen_width_and_edge_findings_and_budget(tmp_path, monkeypatch):
    seen = fake_scan(monkeypatch)
    layout = base_layout(tmp_path)
    layout["profile"] = {"status": "parsed", "geometry_wkb": wkb(box(0, 0, 5, 5))}
    stroke = {"width_mm": 0.01, "geometry_wkb": wkb(LineString([(0, 0), (1, 1)]).buffer(0.01))}
    silk = film("silk", "silkscreen", side="TOP", records=[{"strokes": [stroke], "width_mm": 0.01}])
    layout["films"] = [film("copper", "copper", index=1), film("mask", "mask", side="TOP"), silk]
    monkeypatch.setattr(normalized, "surviving_features", lambda source: [])
    result = normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35},
                                               capability(), {"scan_limits": {"max_findings": 10}})
    fields = {row["field"] for row in result["checks"]}
    assert "gerber_silk_width" in fields
    assert "gerber_silk_edge" in fields
    assert seen["limits"].max_findings == 10

    with pytest.raises(ScanBudgetExceeded, match="发现数超预算"):
        normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35},
                                          capability(), {"scan_limits": {"max_findings": 1}})


def test_nearby_copper_and_mask_pieces_report_gaps(tmp_path, monkeypatch):
    fake_scan(monkeypatch)
    monkeypatch.setattr(normalized, "surviving_features", lambda source: [])
    layout = base_layout(tmp_path)
    near = MultiPolygon([box(0, 0, 1, 1), box(1.05, 0, 2.05, 1)])
    layout["films"] = [
        film("copper", "copper", index=1, geometry_wkb=wkb(near)),
        film("mask", "mask", side="TOP", geometry_wkb=wkb(near)),
    ]
    result = normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35},
                                               capability(), {})
    fields = {row["field"] for row in result["checks"]}
    assert {"gerber_copper_spacing", "gerber_mask_bridge"} <= fields


def test_silkscreen_rule_without_mask_or_outline_is_skipped(tmp_path, monkeypatch):
    fake_scan(monkeypatch)
    monkeypatch.setattr(normalized, "surviving_features", lambda source: [])
    layout = base_layout(tmp_path)
    stroke = {"width_mm": 0.01, "geometry_wkb": wkb(LineString([(0, 0), (1, 1)]).buffer(0.01))}
    layout["films"] = [film("silk", "silkscreen", side="TOP",
                            records=[{"strokes": [stroke], "width_mm": 0.01}])]
    cap = {"silkscreen": {"min_to_solder_mask": {"value": 0.1, "unit": "mm"},
                          "min_to_outline": {"value": 0.1, "unit": "mm"}}}
    result = normalized.scan_normalized_layout(layout, {"layer_count": 2, "copper_um": 35}, cap, {})
    assert result["checks"] == []
