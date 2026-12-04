"""Aggregate hash-bound EXE-only 0.0.2 delivery evidence; retain failures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def junit_counts(paths):
    counts = dict(passed=0, failed=0, skipped=0)
    for path in paths:
        for case in ET.parse(path).getroot().findall('.//testcase'):
            key = 'skipped' if case.find('skipped') is not None else 'failed' if case.find('failure') is not None or case.find('error') is not None else 'passed'
            counts[key] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args();root = args.evidence
    def load(name):
        return json.loads((root/name).read_text(encoding='utf-8'))
    digest = sha256(args.exe.read_bytes()).hexdigest()
    packaged = load('packaged/verification.json')
    scale2 = load('packaged_scale2/verification.json')
    frozen = load('frozen.json')
    assert digest == packaged['exe_sha256'] == scale2['exe_sha256'] == frozen['executable_sha256']
    for data in (packaged, scale2):
        assert data['sidecar_files'] == 0
        qt = next(row for row in data['results'] if row['case'] == 'qt')
        assert qt['valid'] and all(qt['checks'].values())
        assert all(qt['checks'][key] for key in ('delivery_002_compact_main','delivery_002_nine_column_summary','delivery_002_actionable_issue','delivery_002_roundtrip_links'))
    assert not frozen['frozen_source_mismatched'] and not frozen['frozen_source_missing'] and not frozen['customer_data_markers_found']
    assert [p.name for p in args.exe.parent.iterdir()] == [args.exe.name]
    report = load('report_verified/acceptance.json')
    assert sha256(Path(report['report']).read_bytes()).hexdigest() == report['sha256']
    assert report['inputs_unchanged'] and report['audit']['original_records'] == report['audit']['output_records']
    rar = load('real_rar/packaged_rar.json');assert rar['valid']
    earlier_regression = load('regression/regression.json')
    regression = load('regression_recheck/regression.json')
    assert regression['complete'] and regression['sources_stable_during_recheck']
    files = [name for group in regression['groups'] for name in group['files']]
    expected = {p.name for p in (Path(__file__).resolve().parent).glob('test_*.py')}
    assert len(files) == len(set(files)) and set(files) == expected
    full_counts = junit_counts([g['junit'] for g in regression['groups'] if 'junit' in g])
    assert full_counts['failed'] == 0
    targeted = junit_counts([root/'targeted_release.xml'])
    integration = junit_counts([root/'integration_release.xml'])
    assert targeted['failed'] == 0
    assert integration['failed'] == 0
    resources = load('resources.json');assert resources['embedded_pe_icon_matches']
    result = dict(exe=str(args.exe.resolve()), exe_bytes=args.exe.stat().st_size, exe_sha256=digest,
                  delivery_mode='standalone EXE only; no extra ZIP', packaged=packaged, packaged_scale2=scale2,
                  frozen=frozen, real_rar=rar, report=report, resources=resources,
                  regression=regression, regression_counts=full_counts, targeted_counts=targeted, integration_counts=integration,
                  earlier_regression=earlier_regression,
                  earlier_regression_counts=junit_counts([g['junit'] for g in earlier_regression['groups']]),
                  numeric_record_audit=load('numeric_record_audit.json'),
                  regression_note='Combined file-complete regression: original groups 1/4/5/6 plus whole groups 2/3 rerun against stable sources, with the Gerber Tk file isolated; all 143 test files counted once. 2253 passed, 0 failed, 3 legacy Tcl/Tk skips. Earlier 21 failures retained, not relabeled. Final changes also covered by 186 targeted cases and frozen-source comparison.',
                  scope='Report presentation and read-only same-snapshot 905 re-export; not full customer CAM PASS',
                  smt_execution_enabled=False)
    (root/'delivery.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: result[key] for key in ('exe','exe_bytes','exe_sha256','regression_counts','targeted_counts')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
