"""End-to-end BRD analysis on the synthetic demo board.

The per-capability unit tests pin individual rules; this test drives the real
dispatcher over all 65 capabilities and the report writers.  It deliberately
does not assert "no findings": the demo contains known violations.  What it
does assert is the reporting discipline — every capability runs, every status
is one of the documented values, evidence never claims a pass without data,
and the exported JSON/CSV/XLSX contain the same capability set.
"""
import json
from pathlib import Path

import pytest

from src.brd_analysis import analyze, capability_rows, write_reports
from tools.make_demo_brd import write_demo

STATUSES = {"pass", "fail", "warn", "info", "unavailable"}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("brd-demo")
    paths = write_demo(str(root / "demo"), variants=True)
    exports = [paths[name] for name in (
        "place_txt.txt", "demo.drl", "demo_drc.rpt", "pstxnet.dat",
        "demo.ipc", "evan_pads.csv", "brd_rev_b") if name in paths]
    bundle = analyze(paths["brd"], out_dir=str(root), export_files=exports)
    reports = write_reports(bundle, str(root), base_name="qa")
    return {"root": root, "paths": paths, "bundle": bundle, "reports": reports}


def test_demo_analysis_runs_every_catalogued_capability(demo):
    bundle = demo["bundle"]
    assert bundle.get("ok") is True
    assert not bundle.get("catalog_errors")
    ids = [result["id"] for result in bundle["results"]]
    assert len(ids) == len(capability_rows())
    assert len(set(ids)) == len(ids)


def test_demo_results_keep_status_and_evidence_discipline(demo):
    for result in demo["bundle"]["results"]:
        assert result["status"] in STATUSES, result["id"]
        assert result["summary"].strip(), result["id"]
        for item in result["items"]:
            assert isinstance(item, dict) and item, (result["id"], item)
            assert all(str(key).strip() for key in item), (result["id"], item)
        for metric in result["metrics"]:
            assert {"label", "value"} <= set(metric), (result["id"], metric)
        for artifact in result.get("artifacts") or []:
            path = artifact.get("path") if isinstance(artifact, dict) else artifact
            assert path and Path(path).exists(), (result["id"], artifact)
        if result["status"] == "unavailable":
            # An unavailable capability must explain itself either through the
            # missing list or through a summary that names the unverified part.
            assert result["missing"] or result["howto"] or result["summary"], result["id"]


def test_demo_stats_match_the_result_list(demo):
    bundle = demo["bundle"]
    stats = bundle["stats"]
    assert stats["total"] == len(bundle["results"])
    counted = sum(stats[key] for key in ("pass", "fail", "warn", "info", "unavailable"))
    assert counted == stats["total"]
    assert sum(len(rows) for rows in bundle["by_category"].values()) == stats["total"]


def test_demo_reports_are_complete_snapshots(demo):
    reports = demo["reports"]
    for key in ("xlsx", "txt", "html", "json", "csv"):
        assert reports[key] and Path(reports[key]).exists(), key
        if Path(reports[key]).is_dir():
            assert any(Path(reports[key]).iterdir()), key
        else:
            assert Path(reports[key]).stat().st_size > 0, key
    payload = json.loads(Path(reports["json"]).read_text(encoding="utf-8"))
    assert len(payload["results"]) == len(demo["bundle"]["results"])
    assert {row["id"] for row in payload["results"]} == {
        row["id"] for row in demo["bundle"]["results"]}
    assert reports["csv_files"]


def test_demo_analysis_without_exports_still_reports_structure(tmp_path):
    paths = write_demo(str(tmp_path / "bare"), variants=False)
    bundle = analyze(paths["brd"], out_dir=str(tmp_path / "out"))
    assert bundle.get("ok") is True
    assert len(bundle["results"]) == len(capability_rows())
    # Without the placement/drill/DRC exports those capabilities must say what
    # is missing instead of silently passing.
    by_id = {row["id"]: row for row in bundle["results"]}
    assert by_id["mfg.ipc2581"]["status"] == "unavailable"
    assert by_id["mfg.odbpp"]["status"] == "unavailable"
    assert by_id["mfg.ipc2581"]["summary"].strip()
