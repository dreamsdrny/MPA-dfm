"""Source/frozen acceptance for all imported rigid survey rule branches.

Only synthetic evidence is generated, never production measurements. Records
missing reports remain review. This module also exercises the shared geometry
pipeline and Excel export, not merely the comparison function in isolation.
"""
from copy import deepcopy


def witness(rule, branch=0):
    """Synthetic witness for a single conditional branch; never customer data."""
    context={}
    selector=rule.get("selector",{})
    for key,target in selector.items():
        if key.endswith("exclusive"): continue
        context[key]=_middle(target) if isinstance(target,list) else target
    if rule.get("criteria"):
        for key,target in rule["criteria"][branch].get("when",{}).items():
            context[key]=_middle(target) if isinstance(target,list) else target
    values={}
    from src.domain.capability_inspection import _applies
    for spec in rule.get("criteria",[]):
        if _applies(spec.get("when",{}),context,spec) is not True: continue
        target=spec["limit"]
        value=(target[0] if spec["op"]=="enum" else deepcopy(target) if spec["op"].endswith("pair") else
               _middle(target) if spec["op"]=="range" else target+.01 if spec["op"]=="gt" else target)
        if spec["unit"]=="count": value=int(value)
        values[spec["field"]]=dict(value=value,unit=spec["unit"])
    return dict(confirmed=True,source="SYNTHETIC acceptance fixture, not a manufacturing report",scope="synthetic branch",
        supplier_confirmed=True,approval_source="SYNTHETIC supplier confirmation, not production",values=values,context=context)


def _middle(bounds):
    lo,hi=bounds
    return (lo+hi)/2 if lo is not None and hi is not None else lo+1 if hi is None else hi-1


def check_hongban():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from src.application.version import BUILD_ID
    from src.dfm_engine import analyze_design, load_capability, load_capability_db, capability_fingerprint
    from src.domain.capability_inspection import evaluate_capabilities
    from src.domain.layout_checks import scan_layout_checks
    from src.domain.layout_geometry import ScanLimits
    from src.adapters.design_configuration import design_rules
    from src.adapters.object_configuration import object_rules
    from shapely.geometry import GeometryCollection

    results=[];counts={}
    db=load_capability_db()
    for level in ("standard","automotive","extreme"):
        cap=load_capability(level=level)
        rules=cap["inspection_rules"]
        counts[level]=dict(total=len(rules),numeric=sum(r["mode"]=="numeric" for r in rules.values()),
            evidence=sum(r["mode"]=="evidence" for r in rules.values()))
        for path,rule in rules.items():
            subset=dict(inspection_rules={path:rule})
            missing=evaluate_capabilities(subset)[0]
            assert missing["status"]=="info" and missing["coverage_state"]=="缺数据",(level,path,"missing")
            if rule["mode"]=="evidence":
                row=dict(capability_path=path,confirmed=True,source="synthetic report",scope="synthetic",assessment=dict(
                    conforms=True,acceptance_criteria="synthetic project acceptance criteria",report_id="SYNTHETIC-ONLY"))
                checked=evaluate_capabilities(subset,inputs=[row])[0]
                assert checked["status"]=="warn_limit" and checked["coverage_state"]=="证据待复核"
                results.append(dict(level=level,path=path,mode="evidence",valid=True))
                continue
            for branch,spec in enumerate(rule["criteria"]):
                row=dict(witness(rule,branch),capability_path=path)
                good=evaluate_capabilities(subset,inputs=[row])[0]
                assert good["status"]=="pass",(level,path,branch,good)
                bad=deepcopy(row)
                op,target=spec["op"],spec["limit"]
                value=("__unsupported__" if op=="enum" else [max(target)+10,max(target)+10] if op=="max_pair" else
                    [0,0] if op=="min_pair" else target[1]+1 if op=="range" and target[1] is not None else
                    target[0]-1 if op=="range" else target if op=="gt" else target+1 if op in ("max","exact") else target-(1 if spec["unit"]=="count" else .001))
                bad["values"][spec["field"]]["value"]=value
                try:
                    failure=evaluate_capabilities(subset,inputs=[bad])[0]
                except ValueError:
                    # Physically impossible inputs (e.g. fill>100%) must be
                    # rejected, not made a syntactically valid measurement.
                    failure=dict(status="fail")
                assert failure["status"]=="fail",(level,path,branch,failure)
                results.append(dict(level=level,path=path,branch=branch,mode="numeric",valid=True))
    # Explicit input must traverse the same shared geometry pipeline used by
    # Gerber and normalized IPC-2581/ODB++.
    cap=load_capability()
    row=dict(capability_path="surface_finish/ENIG",confirmed=True,source="synthetic XRF",scope="sample",
        values=dict(gold=dict(value=.07,unit="um"),nickel=dict(value=4,unit="um")))
    scanned=scan_layout_checks(".",[],set(),[],[],GeometryCollection(),cap,[],dict(capability_inputs=[row]),ScanLimits(),
        object_rule_bundle=object_rules(),design_rule_bundle=design_rules())
    assert scanned["capability_input_rows"][0]["status"]=="fail"
    # Frozen executable must also exercise both normalized manufacturing routes.
    from src.adapters.normalized_manufacturing import scan_normalized_layout
    with TemporaryDirectory(prefix="hongban-normalized-") as temp:
        for format_name in ("odb","ipc2581"):
            layout=dict(format=format_name,source_path=temp,films=[dict(name="TOP",role="copper",copper_index=1,
                source="SYNTHETIC TOP",geometry_wkb=GeometryCollection().wkb_hex,records=[],status="parsed")],holes=[],copper_layer_count=2)
            normalized=scan_normalized_layout(layout,dict(copper_um=35,layer_count=2,
                stackup=[dict(index=1,copper_um=35),dict(index=2,copper_um=35)]),cap,dict(capability_inputs=[row]))
            assert normalized["capability_input_rows"][0]["status"]=="fail"
    from src.domain.capability_inspection import merge_input_rows
    from src.domain.inspection_state import reconcile_inspections
    from src.domain.verdict import finalize_verdict
    base=analyze_design({})
    merge_input_rows(base,scanned["capability_input_rows"])
    reconcile_inspections(base);finalize_verdict(base)
    assert base["verdict_code"]=="fail" and not base["releasable"]
    from src.dfm_report import build_dfm_workbook
    from openpyxl import load_workbook
    with TemporaryDirectory(prefix="hongban-acceptance-") as temp:
        path=Path(temp)/"report.xlsx"
        wb=build_dfm_workbook(base);wb.save(path);wb.close()
        wb=load_workbook(path,read_only=True)
        assert "能力库覆盖" in wb.sheetnames
        wb.close()
    return dict(valid=True,build_id=BUILD_ID,source_sha256=db["meta"]["rigid_source_sha256"],rule_sha256=capability_fingerprint(),
        counts=counts,checks=results,pipeline_and_report=True,scope="synthetic only; evidence/reference gaps never prove manufacturing release")
