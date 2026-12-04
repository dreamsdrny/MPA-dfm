"""SMT extended-object checks: V-CUT, package dimensions, test pads, shields.

The geometry helpers live in ``smt_objects``; this module adds measurements that
need confirmed object attributes.  Tests use synthetic shapely polygons and a
minimal rule map, so any status/warning regression is visible without a board.
"""
import pytest
from shapely.geometry import LineString, Polygon

from src.domain.smt_extended import (
    PACKAGE_FIELDS,
    TEST_FIELDS,
    VCUT_FIELDS,
    check_extended_objects,
)


def rules_for(*fields, value=0.2, unit="mm", op=">="):
    return {field: {"id": field, "field": field, "unit": unit, "op": op,
                    "value": value} for field in fields}


def box(x=0, y=0, size=1):
    return Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


def component(refdes="U1", side="TOP", category="bga", shape=None,
              boundary="body", height_mm=None, confirmed=False, **extra):
    row = {"refdes": refdes, "side": side, "category": category,
           "shape": box() if shape is None else shape, "boundary": boundary,
           "height_mm": height_mm,
           "package_dimensions_confirmed": confirmed}
    row.update(extra)
    return row


def flat(evidence, field):
    return {record["status"] for record in evidence.get(field, [])}


# --------------------------------------------------------------------- V-CUT
def test_unconfirmed_vcut_lines_are_reviewed():
    evidence = {}
    check_extended_objects({"vcut_lines": [{"confirmed": False}]},
                           rules_for(*VCUT_FIELDS), evidence, "synthetic", [], None)
    assert set(evidence) == VCUT_FIELDS
    assert all("review" in flat(evidence, field) for field in VCUT_FIELDS)


def test_confirmed_vcut_requires_two_points_and_positive_length():
    with pytest.raises(ValueError, match="两个"):
        check_extended_objects({"vcut_lines": [{"confirmed": True, "points": [[0, 0]]}]},
                               rules_for(*VCUT_FIELDS), {}, "synthetic", [], None)
    with pytest.raises(ValueError, match="长度必须大于零"):
        check_extended_objects({"vcut_lines": [{"confirmed": True,
                                                "points": [[1, 1], [1, 1]]}]},
                               rules_for(*VCUT_FIELDS), {}, "synthetic", [], None)


def test_vcut_measures_body_and_flags_place_bound_and_missing_shape():
    rules = rules_for("component_to_vcut", "bga_to_vcut")
    data = {"vcut_lines": [{"confirmed": True, "points": [[0, 0], [10, 0]]}],
            "complete": {"vcut_lines": True, "components": True}}
    body = component(shape=box(0, 1), boundary="body")
    place = component(refdes="U2", shape=box(2, 1), boundary="place_bound")
    missing = component(refdes="U3", shape=None)
    missing["shape"] = None
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", [body, place, missing], None)
    assert "pass" in flat(evidence, "component_to_vcut")
    assert any("PLACE_BOUND" in record["reason"] for record in evidence["component_to_vcut"])
    assert any("缺少已确认器件轮廓" in record["reason"] for record in evidence["component_to_vcut"])


def test_vcut_completeness_missing_and_not_applicable():
    rules = rules_for(*VCUT_FIELDS)
    evidence = {}
    check_extended_objects({"vcut_lines": [], "complete": {"vcut_lines": True}},
                           rules, evidence, "synthetic", [], None)
    assert all(flat(evidence, field) == {"not_applicable"} for field in VCUT_FIELDS)

    evidence = {}
    check_extended_objects({"vcut_lines": [], "complete": {}},
                           rules, evidence, "synthetic", [], None)
    assert all(flat(evidence, field) == {"missing"} for field in VCUT_FIELDS)


def test_confirmed_vcut_without_component_list_is_incomplete():
    rules = rules_for("component_to_vcut")
    evidence = {}
    data = {"vcut_lines": [{"confirmed": True, "points": [[0, 0], [10, 0]]}],
            "complete": {"vcut_lines": True}}
    check_extended_objects(data, rules, evidence, "synthetic", [], None)
    assert "missing" in flat(evidence, "component_to_vcut")


# --------------------------------------------------------------------- packages
def test_package_dimensions_measure_and_missing():
    rules = rules_for("bga_pitch", "bga_ball_diameter", "bga_body_length",
                      "bga_body_width", "bga_body_thickness")
    confirmed = component(confirmed=True, pitch_mm=0.4, ball_diameter_mm=0.25,
                          body_length_mm=5, body_width_mm=5, height_mm=1.0)
    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [confirmed], None)
    assert flat(evidence, "bga_pitch") == {"pass"}
    assert all(flat(evidence, field) == {"pass"} for field in rules)

    missing = component(confirmed=False)
    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [missing], None)
    assert flat(evidence, "bga_pitch") == {"missing"}


def test_package_dimensions_reject_non_positive_value():
    rules = rules_for("bga_pitch")
    bad = component(confirmed=True, pitch_mm=0)
    with pytest.raises(ValueError, match="必须大于零"):
        check_extended_objects({"complete": {"components": True}}, rules, {},
                               "synthetic", [bad], None)


def test_unknown_category_marks_package_and_vcut_for_review():
    rules = rules_for("bga_pitch", "component_to_vcut", "qfp_pitch")
    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [component(category="")], None)
    assert "review" in flat(evidence, "bga_pitch")
    assert "review" in flat(evidence, "component_to_vcut")


def test_qfp_and_connector_package_mapping():
    rules = rules_for("qfp_pitch", "connector_pitch")
    qfp = component(refdes="U1", category="qfp", confirmed=True, pitch_mm=0.5)
    conn = component(refdes="J1", category="connector", confirmed=True, pitch_mm=1.0)
    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [qfp, conn], None)
    assert flat(evidence, "qfp_pitch") == {"pass"}
    assert flat(evidence, "connector_pitch") == {"pass"}


def test_package_fields_without_component_list_are_reviewed():
    rules = rules_for("bga_pitch")
    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [], None)
    assert "review" in flat(evidence, "bga_pitch")


def test_package_fields_are_missing_when_component_list_incomplete():
    rules = rules_for("bga_pitch")
    confirmed = component(confirmed=True, pitch_mm=0.4)
    evidence = {}
    check_extended_objects({"complete": {}}, rules, evidence,
                           "synthetic", [confirmed], None)
    assert "missing" in flat(evidence, "bga_pitch")

    evidence = {}
    check_extended_objects({"complete": {"components": True}}, rules, evidence,
                           "synthetic", [component(category="chip_0402")], None)
    assert "not_applicable" in flat(evidence, "bga_pitch")


# --------------------------------------------------------------------- test pads
def pad(**overrides):
    row = {"confirmed": True, "refdes": "TP1", "side": "TOP", "x_mm": 2.5, "y_mm": 2.5,
           "outline": [[2, 2], [3, 2], [3, 3], [2, 3]], "diameter_mm": 1.0}
    row.update(overrides)
    return row


def test_unconfirmed_test_pads_are_reviewed():
    evidence = {}
    check_extended_objects({"test_pads": [{"confirmed": False}]},
                           rules_for(*TEST_FIELDS), evidence, "synthetic", [], None)
    assert set(evidence) == TEST_FIELDS
    assert all("review" in flat(evidence, field) for field in TEST_FIELDS)


def test_test_pad_diameter_edge_and_pitch_measurements():
    rules = rules_for("test_pad_diameter", "test_pad_to_edge", "test_pad_pitch")
    board = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    data = {"test_pads": [pad(), pad(refdes="TP2", x_mm=4.5, y_mm=2.5,
                                      outline=[[4, 2], [5, 2], [5, 3], [4, 3]])],
            "complete": {"test_pads": True, "components": True, "shields": True}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", [], board)
    assert flat(evidence, "test_pad_diameter") == {"pass"}
    assert flat(evidence, "test_pad_to_edge") == {"pass"}
    assert flat(evidence, "test_pad_pitch") == {"pass"}
    assert any(record.get("other_refdes") == "TP2"
               for record in evidence["test_pad_pitch"])


def test_test_pad_edge_falls_back_to_zero_outside_board():
    rules = rules_for("test_pad_to_edge")
    board = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
    outside = pad(x_mm=20, y_mm=20,
                  outline=[[19, 19], [20, 19], [20, 20], [19, 20]])
    evidence = {}
    check_extended_objects({"test_pads": [outside],
                            "complete": {"test_pads": True, "components": True,
                                         "shields": True}},
                           rules, evidence, "synthetic", [], board)
    assert any(record.get("actual") == 0 for record in evidence["test_pad_to_edge"])


def test_test_pad_missing_diameter_and_outline():
    rules = rules_for("test_pad_diameter", "test_pad_to_edge")
    data = {"test_pads": [pad(diameter_mm=None, outline=None)],
            "complete": {"test_pads": True, "components": True, "shields": True}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", [], None)
    assert "missing" in flat(evidence, "test_pad_diameter")
    assert "missing" in flat(evidence, "test_pad_to_edge")


def test_test_pad_rejects_non_positive_diameter():
    with pytest.raises(ValueError, match="直径必须大于零"):
        check_extended_objects({"test_pads": [pad(diameter_mm=0)]},
                               rules_for("test_pad_diameter"), {}, "synthetic", [], None)


def test_component_height_classes_are_measured_per_side():
    rules = rules_for("test_pad_to_low_component", "test_pad_to_mid_component",
                      "test_pad_to_high_component")
    comps = [component(refdes="C1", height_mm=3, confirmed=True, shape=box(5, 5)),
             component(refdes="C2", height_mm=6, confirmed=True, shape=box(7, 5)),
             component(refdes="C3", height_mm=9, confirmed=True, shape=box(9, 5)),
             component(refdes="C4", side="BOTTOM", height_mm=3, confirmed=True,
                       shape=box(5, 5))]
    data = {"test_pads": [pad()],
            "complete": {"test_pads": True, "components": True, "shields": True}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", comps, None)
    assert flat(evidence, "test_pad_to_low_component") == {"pass"}
    assert flat(evidence, "test_pad_to_mid_component") == {"pass"}
    assert flat(evidence, "test_pad_to_high_component") == {"pass"}


def test_component_height_unknown_is_reviewed_and_negative_rejected():
    rules = rules_for("test_pad_to_low_component")
    data = {"test_pads": [pad()],
            "complete": {"test_pads": True, "components": True, "shields": True}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic",
                           [component(height_mm=None)], None)
    assert "review" in flat(evidence, "test_pad_to_low_component")

    with pytest.raises(ValueError, match="必须大于零"):
        check_extended_objects(data, rules, {}, "synthetic",
                               [component(category="qfp", height_mm=0, confirmed=True)], None)


def test_test_pad_component_list_completeness_is_marked():
    rules = rules_for("test_pad_to_low_component", "test_pad_to_mid_component",
                      "test_pad_to_high_component")
    data = {"test_pads": [pad()], "complete": {"test_pads": True, "components": False}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", [], None)
    assert "missing" in flat(evidence, "test_pad_to_low_component")


# --------------------------------------------------------------------- shields
def test_shield_measurements_and_reviews():
    rules = rules_for("test_pad_to_shield")
    data = {"test_pads": [pad()],
            "shields": [{"confirmed": True, "side": "TOP",
                         "outline": [[5, 5], [7, 5], [7, 7], [5, 7]]},
                        {"confirmed": True, "side": "TOP"},
                        {"confirmed": False}],
            "complete": {"test_pads": True, "components": True, "shields": True}}
    evidence = {}
    check_extended_objects(data, rules, evidence, "synthetic", [], None)
    assert "pass" in flat(evidence, "test_pad_to_shield")
    assert any("缺少测试点或屏蔽罩轮廓" in record["reason"]
               for record in evidence["test_pad_to_shield"])
    assert any("屏蔽罩轮廓或面别未确认" in record["reason"]
               for record in evidence["test_pad_to_shield"])


# --------------------------------------------------------------------- completeness
def test_test_pad_completeness_controls_missing_and_not_applicable():
    rules = rules_for("test_pad_diameter")
    evidence = {}
    check_extended_objects({"test_pads": [pad()], "complete": {}},
                           rules, evidence, "synthetic", [], None)
    assert "missing" in flat(evidence, "test_pad_diameter")

    evidence = {}
    check_extended_objects({"test_pads": [], "complete": {"test_pads": True}},
                           rules, evidence, "synthetic", [], None)
    assert flat(evidence, "test_pad_diameter") == {"not_applicable"}
