"""Presentation-only low-priority selection keys."""
import json

from src.domain.report_priority import (is_low_priority, keep_key_list, keep_keys,
                                        report_keep_key)


def test_is_low_priority_accepts_low_and_info_spellings():
    for severity in ("低", "low", "LOW", "info", "Info", "INFO"):
        assert is_low_priority({"severity": severity}) is True
    for severity in ("high", "WARN", "", None, "medium"):
        assert is_low_priority({"severity": severity}) is False


def test_smt_keys_use_first_available_identity_field():
    assert report_keep_key({"scope": "smt", "field": "spacing"}) == json.dumps(
        ["SMT", "spacing"], ensure_ascii=False)
    assert report_keep_key({"scope": "SMT", "rule": "r1"}) == json.dumps(
        ["SMT", "r1"], ensure_ascii=False)
    assert report_keep_key({"scope": "SMT", "id": "i1"}) == json.dumps(
        ["SMT", "i1"], ensure_ascii=False)
    assert report_keep_key({"scope": "SMT", "code": "c1"}) == json.dumps(
        ["SMT", "c1"], ensure_ascii=False)
    assert report_keep_key({"scope": "SMT", "label": "l1"}) == json.dumps(
        ["SMT", "l1"], ensure_ascii=False)
    assert report_keep_key({"scope": "SMT"}) == json.dumps(["SMT", ""], ensure_ascii=False)


def test_pcb_keys_use_explicit_identity_before_rule_identity():
    explicit = {"scope": "pcb", "identity": ["rule", "mm", "1.0"]}
    assert report_keep_key(explicit) == json.dumps(
        ["PCB", "rule", "mm", "1.0"], ensure_ascii=False)

    derived = {"rule": "铜距", "severity": "高", "limit_id": "L1"}
    key = json.loads(report_keep_key(derived))
    assert key[0] == "PCB" and key[1] == "铜距"


def test_keep_keys_normalises_common_shapes():
    assert keep_keys(None) == set()
    assert keep_keys("") == set()
    assert keep_keys("a") == {"a"}
    assert keep_keys(["a", "", None, 3]) == {"a", "3"}
    assert keep_keys(("x", "y")) == {"x", "y"}
    assert keep_keys({"z"}) == {"z"}
    assert keep_keys(42) == set()


def test_keep_key_list_is_unique_and_stable():
    records = [
        {"scope": "SMT", "field": "a"},
        {"scope": "SMT", "field": "b"},
        {"scope": "SMT", "field": "a"},
    ]
    keys = keep_key_list(records)
    assert keys == [json.dumps(["SMT", "a"], ensure_ascii=False),
                    json.dumps(["SMT", "b"], ensure_ascii=False)]
