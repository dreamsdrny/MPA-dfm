"""Rigid CX (stack-up config/catalogue) generator units.

The existing regression file exercises the real Stack-up demo when it exists.
These tests use only synthetic documents so every validation and warning
branch is reachable on any machine.  The generator never claims a fabrication
approval; assertions check that unknown thicknesses stay ``None`` and that
fallbacks are reported instead of silently accepted.
"""
import math

import pytest

from src.domain import rigid_cross_section as rigid
from src.domain.rigid_cross_section import (
    _catalogue,
    _core_positions,
    _flag,
    _match_material,
    _number,
    _parse_pairs,
    _resolve_material,
    _text,
    extract_document,
    generate,
    to_stackup_payload,
)


def catalogue():
    return {
        "FAM": [
            {"type": "CORE", "code": "C1", "rc": 60, "database_ply": 1,
             "nominal_mm": 0.10, "dk": 4.2, "df": 0.02, "source_row": 3},
            {"type": "PP", "code": "P1", "rc": 65, "database_ply": 1,
             "nominal_mm": 0.08, "dk": 3.9, "df": 0.018, "source_row": 4},
        ],
        "ALT": [
            {"type": "PP", "code": "P2", "rc": 70, "database_ply": 2,
             "nominal_mm": 0.09, "dk": 3.8, "df": 0.017, "source_row": 5},
        ],
    }


def document(**config_overrides):
    config = {
        "layers": 4, "core_count": 1, "symmetric": True,
        "family1": "FAM", "target_mm": 1.0, "measure": "SM-SM",
        "ink": "阻焊", "sm_um": 20,
    }
    config.update(config_overrides)
    return {"config": config, "catalogue": catalogue(),
            "source": {"file": "synthetic.json"}}


# --------------------------------------------------------------------- scalars
def test_text_number_and_flag_coercion():
    assert _text(None) == ""
    assert _text(3.0) == "3"
    assert _text("  L1 ") == "L1"
    assert _number(" 12% ") == 12.0
    assert _number("12％") == 12.0
    assert _number(None, optional=True) is None
    assert _number("NA", optional=True) is None
    with pytest.raises(ValueError, match="无效数字"):
        _number("abc")
    with pytest.raises(ValueError, match="必须有限"):
        _number(float("inf"))

    assert _flag("", default=True) is True
    assert _flag("yes") is True
    assert _flag("是") is True
    assert _flag("no") is False
    assert _flag(None) is False


# --------------------------------------------------------------------- pairs
def test_parse_pairs_accepts_separators_and_l_prefix():
    assert _parse_pairs("", 4) == []
    assert _parse_pairs("NA", 4) == []
    assert _parse_pairs("L1-L2；L3/L4", 4) == [(1, 2), (3, 4)]
    assert _parse_pairs("1-2,3-4", 4) == [(1, 2), (3, 4)]
    assert _parse_pairs(" 1-2 ", 4) == [(1, 2)]


@pytest.mark.parametrize("value, message", [
    ("1_2", "层对格式错误"),
    ("1-1", "层对越界或相同"),
    ("0-2", "层对越界或相同"),
    ("1-5", "层对越界或相同"),
    ("1-2,1-2", "层对重复"),
])
def test_parse_pairs_rejects_bad_tokens(value, message):
    with pytest.raises(ValueError, match=message):
        _parse_pairs(value, 4)


def test_core_positions_manual_and_automatic():
    assert _core_positions(6, 2, "L1-L2,L3-L4") == [1, 3]
    assert _core_positions(6, 2, "") == [2, 4]
    assert _core_positions(8, 1, "") == [4]
    assert _core_positions(8, 1, "", symmetric=False) == [4]


@pytest.mark.parametrize("args, message", [
    ((6, 1, "1-3", True), "只能指定相邻层"),
    ((6, 2, "1-2", True), "数量与CORE数量不一致"),
    ((6, 7, "", True), "CORE数量须在0至层间数量内"),
])
def test_core_positions_errors(args, message):
    with pytest.raises(ValueError, match=message):
        _core_positions(*args)


def test_core_positions_reverse_duplicate_is_rejected():
    with pytest.raises(ValueError, match="正反重复"):
        _core_positions(6, 2, "1-2,2-1")


# --------------------------------------------------------------------- materials
def test_match_material_prefers_exact_rc_then_single_ply():
    records = _catalogue(document())
    picked, fallback = _match_material(records["FAM"], "PP", "P1", 65)
    assert picked["code"] == "P1" and fallback is False

    picked, fallback = _match_material(records["FAM"], "PP", "P1", 99)
    assert picked["code"] == "P1" and fallback is True

    with pytest.raises(ValueError, match="材料库无"):
        _match_material(records["FAM"], "CORE", "P1", None)


def test_match_material_prefers_database_ply_row():
    records = [{"type": "PP", "code": "P", "rc": 60, "database_ply": 3,
                "nominal_mm": None, "dk": None, "df": None, "source_row": 1},
               {"type": "PP", "code": "P", "rc": 60, "database_ply": 1,
                "nominal_mm": 0.1, "dk": None, "df": None, "source_row": 2}]
    picked, fallback = _match_material(records, "PP", "P", None)
    assert picked["source_row"] == 2 and fallback is False


def test_resolve_material_uses_family_then_index_fallback():
    doc = {"catalogue": _catalogue(document()),
           "index": [{"family": "ALT"}, {"name": "FAM"}]}
    record, fallback, family = _resolve_material(doc, "FAM", "PP", "P1", None)
    assert record["code"] == "P1" and family == "FAM" and fallback is False

    record, fallback, family = _resolve_material(doc, "FAM", "PP", "P2", None)
    assert record["code"] == "P2" and family == "ALT"

    with pytest.raises(ValueError, match="材料系列不存在"):
        _resolve_material(doc, "NOPE", "PP", "P1", None)
    with pytest.raises(ValueError, match="MaterialsIndex"):
        _resolve_material(doc, "FAM", "PP", "UNKNOWN", None)


# --------------------------------------------------------------------- document
def test_extract_document_accepts_wrappers_and_rejects_other_shapes():
    core = {"config": {}, "catalogue": {}}
    for key in ("rigid", "rigid_cross_section", "cross_section", "rigid_stackup"):
        assert extract_document({key: core}) is core
    assert extract_document(core) is core
    assert extract_document({"rigid": {"config": {}}}) is None
    assert extract_document([]) is None
    assert extract_document(None) is None


def test_catalogue_cleans_rows_and_rejects_empty_input():
    doc = {"catalogue": {"FAM": [
        {"type": "pp", "code": "  P1 ", "rc": "60%", "nominal_mm": 0.1,
         "dk": 4.0, "df": 0.02},
        {"type": "OTHER", "code": "X"},
        {"type": "CORE", "code": ""},
        "not-a-row",
    ]}}
    cleaned = _catalogue(doc)
    assert cleaned["FAM"] == [{
        "type": "PP", "code": "P1", "rc": 60.0, "database_ply": None,
        "nominal_mm": 0.1, "dk": 4.0, "df": 0.02,
        "source_row": None, "origin": None, "note": None,
    }]

    with pytest.raises(ValueError, match="缺少 catalogue"):
        _catalogue({})
    with pytest.raises(ValueError, match="不是列表"):
        _catalogue({"catalogue": {"FAM": "nope"}})
    with pytest.raises(ValueError, match="没有 CORE/PP"):
        _catalogue({"catalogue": {"FAM": [{"type": "OTHER", "code": "X"}]}})


# --------------------------------------------------------------------- generate
def test_generate_minimal_stackup_and_totals():
    result = generate(document())
    assert result["cores"] == [2]
    copper = [row for row in result["rows"] if str(row["id"]).startswith("L")]
    assert [row["id"] for row in copper] == ["L1", "L2", "L3", "L4"]
    assert all(row["actual_mm"] is not None for row in result["rows"])
    assert result["totals"]["actual_mm"] == round(
        sum(row["actual_mm"] for row in result["rows"]), 6)
    assert result["totals"]["delta_mm"] is not None
    assert any("目标总厚只是对照" in text for text in result["warnings"])
    assert result["source"] == {"file": "synthetic.json"}


@pytest.mark.parametrize("overrides, message", [
    ({"layers": 0}, "层数须为1–50整数"),
    ({"layers": 51}, "层数须为1–50整数"),
    ({"layers": 4.5}, "层数须为1–50整数"),
    ({"core_count": 1.5}, "CORE数量须为0–\\(层数-1\\)整数"),
    ({"core_count": 5}, "CORE数量须为0–\\(层数-1\\)整数"),
])
def test_generate_rejects_invalid_layer_counts(overrides, message):
    doc = document()
    doc["config"].update(overrides)
    with pytest.raises(ValueError, match=message):
        generate(doc)


def test_generate_rejects_missing_config():
    doc = document()
    doc["config"] = None
    with pytest.raises(ValueError, match="缺少 config"):
        generate(doc)


def test_generate_auto_core_positions_cannot_satisfy_count(monkeypatch):
    from src.domain import rigid_cross_section as module
    monkeypatch.setattr(module, "_core_positions", lambda *args, **kwargs: [])
    with pytest.raises(ValueError, match="不能满足数量"):
        generate(document())


@pytest.mark.parametrize("overrides, message", [
    ({"family1": "NOPE"}, "主要材料系列不在材料明细库中"),
    ({"target_mm": 0}, "目标总厚须>0"),
    ({"measure": "XX"}, "量测方式不支持"),
    ({"sm_um": -1}, "阻焊厚度不能为负"),
    ({"blind_mode": "bad"}, "激光孔定义方式无效"),
])
def test_generate_rejects_invalid_config(overrides, message):
    with pytest.raises(ValueError, match=message):
        generate(document(**overrides))


def test_generate_requires_second_family_for_mixed_stackup():
    doc = document(mixed=True, family2="NOPE")
    with pytest.raises(ValueError, match="第二材料系列"):
        generate(doc)


def test_generate_single_layer_and_au_au_warnings():
    single = generate(document(layers=1, core_count=0))
    assert any("单层板不能建立层间通孔" in text for text in single["warnings"])

    gold = generate(document(measure="Au-Au"))
    assert any("Au-Au暂不计入金厚" in text for text in gold["warnings"])
    masks = [row for row in gold["rows"] if str(row["id"]).startswith("S/M")]
    assert all(row["customer_um"] is None and row["actual_mm"] == 0.0 for row in masks)


def test_generate_interlayer_and_copper_overrides():
    doc = document(
        interlayers=[{"pair": 1, "family": "FAM", "code": "P1", "ply": 2}],
        coppers=[{"layer": "L1", "layer_type": "Signal", "copper": "CUSTOM",
                  "residual": 80, "customer_um": 35, "plant_um": 10}],
    )
    result = generate(doc)
    first = next(row for row in result["rows"] if row["id"] == "L1")
    assert first["source"] == "Rigid CX config.coppers / L1"
    assert (first["residual"], first["customer_um"], first["plant_um"]) == (80, 35, 10)
    dielectric = next(row for row in result["rows"]
                      if row["id"] == "PP" and row["pair"] == "L1-L2")
    assert dielectric["ply"] == 2
    assert dielectric["vendor_mm"] == pytest.approx(0.16)


@pytest.mark.parametrize("items, message", [
    ([{"pair": 0}], "层间配置重复或超出层数"),
    ([{"pair": 1}, {"pair": 1}], "层间配置重复或超出层数"),
    ([{"pair": "bad"}], "无效数字"),
])
def test_generate_rejects_bad_interlayers(items, message):
    with pytest.raises(ValueError, match=message):
        generate(document(interlayers=items))


@pytest.mark.parametrize("coppers, message", [
    ([{"layer": "L9"}], "铜层配置编号无效"),
    ([{"layer": "X1"}], "铜层配置编号无效"),
    ([{"layer": "L1"}, {"layer": "L1"}], "铜层配置编号无效"),
])
def test_generate_rejects_bad_copper_layers(coppers, message):
    with pytest.raises(ValueError, match=message):
        generate(document(coppers=coppers))


@pytest.mark.parametrize("override, message", [
    ({"customer_um": 0}, "铜厚须>0"),
    ({"residual": 150}, "残铜率须0–100"),
    ({"plant_um": -1}, "厂规厚度不能为负"),
])
def test_generate_rejects_bad_copper_values(override, message):
    with pytest.raises(ValueError, match=message):
        generate(document(coppers=[dict(layer="L1", **override)]))


def test_generate_symmetric_mirror_ignores_different_lower_selection():
    doc = document(interlayers=[{"pair": 3, "code": "OTHER"}])
    result = generate(doc)
    assert any("按对称模式镜像上半层间" in text for text in result["warnings"])


def test_generate_unknown_family_selection_and_missing_kind():
    with pytest.raises(ValueError, match="未知材料系列"):
        generate(document(interlayers=[{"pair": 1, "family": "NOPE"}]))

    doc = document()
    doc["catalogue"]["FAM"] = [{"type": "PP", "code": "P1", "rc": 65,
                                "nominal_mm": 0.08, "database_ply": 1}]
    with pytest.raises(ValueError, match="没有CORE明细"):
        generate(doc)


def test_generate_cross_family_fallback_does_not_multiply_ply():
    doc = document(interlayers=[{"pair": 1, "code": "P2", "ply": 2}])
    doc["index"] = [{"family": "ALT"}]
    result = generate(doc)
    dielectric = next(row for row in result["rows"]
                      if row["id"] == "PP" and row["pair"] == "L1-L2")
    assert dielectric["resolved_family"] == "ALT"
    assert dielectric["vendor_mm"] == pytest.approx(0.09)
    assert any("跨材料兜底到ALT" in text for text in result["warnings"])
    assert any("跨材料兜底分支不乘ply" in text for text in result["warnings"])
    assert any("原库ply=2" in text for text in result["warnings"])


def test_generate_reports_rc_fallback():
    result = generate(document(interlayers=[{"pair": 1, "rc": 99}]))
    assert any("RC=99无精确匹配" in text for text in result["warnings"])


def test_generate_rejects_non_integer_ply():
    with pytest.raises(ValueError, match="ply须为正整数"):
        generate(document(interlayers=[{"pair": 1, "ply": 1.5}]))


def test_generate_uses_core_um_and_rejects_non_positive():
    result = generate(document(core_um=150))
    core = next(row for row in result["rows"]
                if row["id"] == "CORE" and row["pair"] == "L2-L3")
    assert core["vendor_mm"] == pytest.approx(0.15)

    with pytest.raises(ValueError, match="CORE指定厚度须>0"):
        generate(document(core_um=0))


def test_generate_reports_missing_thickness_and_uses_catalogue_df():
    doc = document()
    doc["catalogue"]["FAM"][0]["nominal_mm"] = None
    doc["catalogue"]["FAM"][0]["df"] = None
    result = generate(doc)
    core = next(row for row in result["rows"]
                if row["id"] == "CORE" and row["pair"] == "L2-L3")
    assert core["vendor_mm"] is None and core["actual_mm"] is None
    assert core["df"] == pytest.approx(0.018)
    assert result["totals"]["actual_mm"] is None
    assert result["totals"]["delta_mm"] is None
    assert any("厚度缺失" in text for text in result["warnings"])
    assert any("不能当作完整板厚" in text for text in result["warnings"])


def test_generate_skips_non_dict_lists_and_blank_pair_tokens():
    doc = document(interlayers=[None, {"pair": 1, "ply": 1}],
                   coppers=[None], manual_core=" 1-2 ")
    doc["config"]["layers"] = 2
    doc["config"]["core_count"] = 1
    result = generate(doc)
    assert result["cores"] == [1]


def test_generate_reports_asymmetric_core_and_mixed_mirror_warnings():
    doc = document(layers=6, core_count=2, symmetric=True, target_mm=1.2,
                    manual_core="1-2,3-4")
    result = generate(doc)
    assert any("CORE位置不完全对称" in text for text in result["warnings"])

    mixed = document(layers=6, core_count=0, mixed=True, family2="ALT",
                     target_mm=1.2)
    result = generate(mixed)
    assert any("对称镜像优先于混压" in text for text in result["warnings"])
    assert not any(row.get("family") == "ALT" for row in result["rows"])


@pytest.mark.parametrize("overrides, message", [
    ({"laser_stages": 1.5}, "Laser阶数须为整数"),
    ({"laser_stages": 5}, "Laser阶数须为整数"),
    ({"blind_mode": "指定层对", "blind_pairs": ""}, "请填写层对"),
    ({"blind_mode": "指定层对", "blind_pairs": "1-2,2-1"}, "正反重复"),
    ({"buried_pairs": "1-3"}, "埋孔应连接内部层"),
    ({"backdrill_pairs": "2-3"}, "背钻须从外层开始"),
    ({"through": False, "backdrill_pairs": "1-2"}, "背钻须从外层开始"),
])
def test_generate_rejects_bad_via_definitions(overrides, message):
    with pytest.raises(ValueError, match=message):
        generate(document(**overrides))


def test_generate_builds_all_via_kinds():
    result = generate(document(
        blind_mode="指定层对", blind_pairs="1-2",
        buried_pairs="2-3", backdrill_pairs="1-2"))
    labels = [via["label"] for via in result["vias"]]
    assert "盲孔 L1-L2" in labels
    assert "埋孔 L2-L3" in labels
    assert "通孔 L1-L4" in labels
    assert "背钻 L1-L2" in labels


def test_generate_stage_mode_builds_symmetric_blind_pairs():
    result = generate(document(laser_stages=1))
    blind = [via for via in result["vias"] if via["type"] == "盲孔"]
    assert [(via["start"], via["end"]) for via in blind] == [(1, 2), (4, 3)]


# --------------------------------------------------------------------- payload
def test_to_stackup_payload_maps_copper_masks_and_dielectrics():
    payload = to_stackup_payload(document(), board_thickness_mm=1.6)
    assert payload["layer_count"] == 4
    assert payload["board_thickness_mm"] == 1.6
    assert payload["board_type"] == "rigid"
    assert payload["source_kind"] == "rigid_cx"
    assert [row["name"] for row in payload["rows"]] == ["L1", "L2", "L3", "L4"]
    assert payload["rows"][0]["design_stackup"] is True
    assert payload["rows"][0]["supplied"] is False
    masks = [row for row in payload["material_stackup"] if row["kind"] == "mask"]
    assert [row["side"] for row in masks] == ["TOP", "BOTTOM"]
    dielectrics = [row for row in payload["material_stackup"] if row["kind"] == "dielectric"]
    assert len(dielectrics) == 3
    assert dielectrics[0]["label"] == "PP L1-L2"
    assert dielectrics[0]["thickness_um"] == pytest.approx(80.0)


def test_to_stackup_payload_mask_uses_actual_when_customer_missing():
    payload = to_stackup_payload(document(measure="Cu-Cu"))
    masks = [row for row in payload["material_stackup"] if row["kind"] == "mask"]
    assert all(row["thickness_um"] == 0.0 for row in masks)


def test_to_stackup_payload_falls_back_to_target_thickness():
    doc = document()
    doc["catalogue"]["FAM"][0]["nominal_mm"] = None
    payload = to_stackup_payload(doc)
    assert payload["board_thickness_mm"] == 1.0
    assert payload["totals"]["actual_mm"] is None


def test_to_stackup_payload_rejects_missing_copper(monkeypatch):
    monkeypatch.setattr(rigid, "generate", lambda doc: {
        "rows": [{"id": "PP"}], "totals": {}, "config": {}, "warnings": [],
        "vias": [], "cores": [],
    })
    with pytest.raises(ValueError, match="未生成铜层"):
        to_stackup_payload({})


def test_to_stackup_payload_uses_vendor_thickness_when_actual_missing(monkeypatch):
    monkeypatch.setattr(rigid, "generate", lambda doc: {
        "rows": [{"id": "L1", "customer_um": 35},
                 {"id": "PP", "actual_mm": None, "vendor_mm": 0.1,
                  "family": "FAM", "code": "P1"}],
        "totals": {"actual_mm": None},
        "config": {"target_mm": 0.5},
        "warnings": [], "vias": [], "cores": [],
    })
    payload = to_stackup_payload({})
    dielectric = [row for row in payload["material_stackup"]
                  if row["kind"] == "dielectric"][0]
    assert dielectric["thickness_um"] == pytest.approx(100.0)
    assert dielectric["material"] == "FAM/P1"
    assert payload["board_thickness_mm"] == 0.5
    assert math.isclose(payload["board_thickness_mm"], 0.5)
