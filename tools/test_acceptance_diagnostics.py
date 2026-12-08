"""Packaged acceptance drivers, exercised against their synthetic fixtures.

These modules are what the release scripts run on the built EXE, so a normal
`pytest tools` should catch a broken acceptance path before packaging.  Each
driver runs in a fresh interpreter: `check_qt` asserts that Tk was never
imported, and the Tk drivers leave a root window alive, so sharing one pytest
process would make the checks depend on test order.

Every assertion also verifies the honesty guards: no customer board, no native
CAD execution, and no full release claim from synthetic input.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _run_driver(module, function, output, *args, **kwargs):
    args_json = json.dumps(list(args))
    kwargs_json = json.dumps(kwargs)
    code = (
        "import json, sys\n"
        f"from {module} import {function}\n"
        "result = " + function
        + "(sys.argv[1], *json.loads(sys.argv[2]), **json.loads(sys.argv[3]))\n"
        "print('<<<RESULT' + json.dumps(result, ensure_ascii=False, default=str) + 'RESULT>>>')\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), env.get("PYTHONPATH", "")) if part)
    # Optional: when the caller asks for sub-process coverage, the driver runs
    # under `coverage run` against its own data file so the parent test run can
    # combine it later.  Normal pytest runs stay dependency-free here.
    coverage_file = env.pop("MPA_DRIVER_COVERAGE", "")
    if coverage_file:
        # The driver runs from a real file (coverage needs a file target) and
        # the guard is required: Qt spawns isolated parser children, and spawn
        # re-imports __main__.
        script_code = (
            "import json, sys\n"
            "def main():\n"
            f"    from {module} import {function}\n"
            "    result = " + function
            + "(sys.argv[1], *json.loads(sys.argv[2]), **json.loads(sys.argv[3]))\n"
            "    print('<<<RESULT' + json.dumps(result, ensure_ascii=False, default=str) + 'RESULT>>>')\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
        )
        with tempfile.TemporaryDirectory(prefix="mpa-driver-") as folder:
            script = Path(folder) / "driver.py"
            script.write_text(script_code, encoding="utf-8")
            command = [sys.executable, "-X", "utf8", "-m", "coverage", "run",
                       "--append", "--source=src",
                       f"--data-file={coverage_file}", str(script),
                       str(output), args_json, kwargs_json]
            process = subprocess.run(
                command, cwd=ROOT, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=600)
    else:
        process = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code, str(output),
             args_json, kwargs_json],
            cwd=ROOT, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=600)
    assert process.returncode == 0, process.stderr[-3000:]
    marker = process.stdout.split("<<<RESULT", 1)[1].split("RESULT>>>", 1)[0]
    return json.loads(marker)


def _assert_synthetic(result):
    assert result["valid"] is True, {
        key: value for key, value in result.get("checks", {}).items() if not value}
    assert (result.get("synthetic_data") or result.get("synthetic")) is True
    assert result.get("customer_board_tested",
                      result.get("real_board_tested",
                                 result.get("real_customer_board_tested"))) is False


def test_qt_workbench_synthetic_acceptance(tmp_path):
    result = _run_driver("src.ui.qt_diagnostic", "check_qt", tmp_path / "qt.png")
    _assert_synthetic(result)
    checks = result["checks"]
    assert checks["five_sections"] and checks["report_option_checklists"]
    assert checks["not_fabricated_full_release"] is True
    assert checks["no_tk_loaded"] is True
    assert checks["third_party_notices_menu"] is True
    for key in ("import_phase_committed", "analysis_phase_committed", "invalidated_result_phase_restored",
                "aborted_import_phase_restored", "failed_analysis_phase_restored",
                "invalid_rule_values_have_field_errors", "zero_rule_preserved"):
        assert checks[key] is True
    assert result["native_cad_executed"] is False
    assert result["full_ipc2581_schema_supported"] is False
    assert (tmp_path / "qt_board.png").exists()


def test_auto_parameters_synthetic_acceptance(tmp_path):
    result = _run_driver("src.ui.auto_parameters_diagnostic",
                         "check_auto_parameters", tmp_path / "auto.png")
    _assert_synthetic(result)
    checks = result["checks"]
    assert checks["x2_network_auto_extracted"] and checks["width_auto_computed"]
    assert checks["native_network_no_csv"] and checks["odb_eda_network_auto_extracted"]
    assert checks["unknown_not_fabricated"] is True
    assert checks["backfill_does_not_invalidate"] is True


def test_brd_auto_synthetic_acceptance(tmp_path):
    result = _run_driver("src.ui.brd_auto_diagnostic",
                         "check_brd_auto", tmp_path / "brd.png")
    _assert_synthetic(result)
    assert result["native_export_simulated"] is True
    assert {case["board_type"] for case in result["cases"]} == {"rigid", "flex"}
    assert all(case["releasable"] is False for case in result["cases"])


def test_source_bundle_synthetic_acceptance(tmp_path):
    result = _run_driver("src.ui.source_bundle_diagnostic",
                         "check_source_bundle", tmp_path / "bundle.png")
    _assert_synthetic(result)
    assert result["callback_errors"] == []
    modes = {case["mode"] for case in result["cases"]}
    assert {"odb_only", "gerber_odb_bom"} <= modes
    assert all(case["releasable"] is False for case in result["cases"])


def test_import_first_network_synthetic_acceptance(tmp_path):
    result = _run_driver("src.ui.import_first_diagnostic",
                         "check_import_first_network", tmp_path / "import.png")
    _assert_synthetic(result)
    checks = result["checks"]
    assert checks["brd_import_is_lightweight"] is True
    assert checks["import_does_not_analyze_or_export"] is True
    assert checks["partial_data_not_released"] is True
    assert checks["no_callback_errors"] is True


def test_packaged_pcb_synthetic_artwork_acceptance(tmp_path):
    from src.application.brd_auto_fixture import simulated_artwork

    films = tmp_path / "films"
    films.mkdir()
    artwork = simulated_artwork(tmp_path / "board.brd", films, "", 0)["directory"]
    result = _run_driver("src.ui.pcb_diagnostic", "check_packaged_pcb",
                         tmp_path / "out" / "pcb.xlsx", gerber=artwork)
    assert result["valid"] is True
    assert result["geometry_executed"] is True
    assert result["editor_launches"] == []
    assert result["source_unchanged"] is True
    assert result["callback_errors"] == []
    assert result["layout_stable"] is True
    assert result["hidden_before_ready"] is True
    assert result["board_type"] == "rigid"
    assert result["verdict"].strip()
    assert Path(result["report"]).exists()
    assert Path(result["preview"]).exists()
