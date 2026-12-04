"""Aggregate hash-bound 0.0.3 EXE-only evidence; never invent a customer PASS."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def junit_counts(paths):
    counts = dict(passed=0, failed=0, skipped=0)
    for path in paths:
        for case in ET.parse(path).getroot().findall(".//testcase"):
            key = ("skipped" if case.find("skipped") is not None else
                   "failed" if case.find("failure") is not None or case.find("error") is not None else
                   "passed")
            counts[key] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    root = args.evidence
    def load(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    digest = sha256(args.exe.read_bytes()).hexdigest()
    packaged = load("release_verify/verification.json")
    scale2 = load("release_verify_scale2/verification.json")
    frozen = load("frozen_r6.json")
    rar = load("real_rar/packaged_rar.json")
    classification = load("real_classification_final.json")
    source_acceptance = Path("output/pcb_batch_20261203/acceptance.json")
    source_audit = json.loads(source_acceptance.read_text(encoding="utf-8"))
    source_evidence = {key: source_audit[key] for key in
                       ("tests", "source_sha256", "real_inputs", "scope")}

    assert digest == packaged["exe_sha256"] == scale2["exe_sha256"] == frozen["executable_sha256"]
    assert packaged["sidecar_files"] == scale2["sidecar_files"] == 0
    for data in (packaged, scale2):
        assert data["expires"] == "2027-01-31"
        qt = next(row for row in data["results"] if row["case"] == "qt")
        assert qt["valid"] and all(qt["checks"].values())
        assert all(qt["checks"][key] for key in (
            "no_tk_loaded", "eq_icon_loaded", "rar_archive_reader",
            "delivery_002_compact_main", "delivery_002_nine_column_summary",
            "delivery_002_actionable_issue", "delivery_002_roundtrip_links"))
        gui = next(row for row in data["results"] if row["case"] == "gui")
        assert gui["business_ui"] and gui["returncode"] == 0
    assert frozen["frozen_src_modules"] == frozen["frozen_source_modules_matched"] == 347
    assert not frozen["frozen_source_mismatched"] and not frozen["frozen_source_missing"]
    assert not frozen["tkinter_included"] and not frozen["qt_webengine_included"]
    assert not frozen["customer_data_markers_found"]
    assert [p.name for p in args.exe.parent.iterdir()] == [args.exe.name]
    assert rar["valid"] and Path(rar["executable"]).resolve() == args.exe.resolve()
    assert classification["inputs_unchanged"]
    kinds = {row["kind"] for row in classification["recognized"]}
    assert kinds == {"brd", "gerber", "odb", "bom"}

    targeted = junit_counts([Path("output/pcb_batch_20261203/targeted_release.xml")])
    pipelines = junit_counts([Path("output/pcb_batch_20261203/pipelines_release.xml")])
    assert targeted["failed"] == 0 and pipelines["failed"] == 0

    build_id = "20261203-EQ-PCB-DFM-0.0.3"
    result = dict(
        product="EQ PCB-DFM", build_id=build_id,
        exe=str(args.exe.resolve()), exe_bytes=args.exe.stat().st_size, exe_sha256=digest,
        delivery_mode="standalone EXE only; no extra ZIP", delivery_members=[args.exe.name],
        license=dict(app_id="Evan.MPA_DFM", starts="2026-12-03", expires="2027-01-31"),
        packaged=packaged, packaged_scale2=scale2, frozen=frozen, real_rar=rar,
        real_input_classification=classification,
        source_acceptance=source_evidence,
        source_acceptance_note=("Source-level test batch predates the final version-string bump; "
                                "the frozen-module comparison confirms the packaged 347 modules match current src."),
        target_tests=targeted, pipeline_tests=pipelines,
        full_customer_multisource_analysis=False,
        smt_execution_enabled=False,
        scope=("0.0.3 multi-source dataset build: packaged GUI/license/scale checks and "
               "actual packaged EXE RAR import pass. Real 905 inputs were content-classified "
               "read-only; no new full customer CAM run and no whole-board production release."),
    )
    (root / "delivery.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "exe": result["exe"], "exe_bytes": result["exe_bytes"],
        "exe_sha256": result["exe_sha256"], "build_id": build_id,
        "target_tests": targeted, "pipeline_tests": pipelines,
        "real_rar": rar["valid"], "frozen_modules": frozen["frozen_src_modules"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
