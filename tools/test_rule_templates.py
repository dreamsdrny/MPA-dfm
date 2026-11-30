"""Bundled templates are saved only on request and never become verdict evidence."""
import csv
import hashlib
import json

import pytest

from src.application.rule_templates import TEMPLATES, save_template, template_path


@pytest.mark.parametrize("key", sorted(TEMPLATES))
def test_bundled_template_saves_byte_for_byte(key, tmp_path):
    name, _label = TEMPLATES[key]
    target = tmp_path / name
    written = save_template(key, target)
    assert written == target
    assert target.read_bytes() == template_path(key).read_bytes()
    assert hashlib.sha256(target.read_bytes()).digest() == hashlib.sha256(
        template_path(key).read_bytes()).digest()


def test_json_templates_remain_blank_and_explicit():
    for key, (name, _label) in TEMPLATES.items():
        if not name.endswith(".json"):
            continue
        data = json.loads(template_path(key).read_text(encoding="utf-8-sig"))
        rules = data.get("assembly_rules") if key == "assembly" else data.get("hole_process_rules")
        assert rules and rules.get("source") == ""
        if key == "assembly":
            assert rules.get("via_in_pad_policy") == "review"
        else:
            assert rules.get("large_hole_min_mm") is None


def test_bom_template_exposes_expected_headers():
    path = template_path("bom_attributes")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    assert header[0] == "refdes" and "side" in header and "category" in header


def test_unknown_template_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        save_template("not-a-template", tmp_path / "x.json")
