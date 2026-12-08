"""Synthetic executable acceptance for deep findings, rule binding and spans."""
from copy import deepcopy


def check_priority5(result):
    from src.application.qt_workbench import attach_brd_deep_result
    from src.application.deep_manufacturing import _connectivity_inputs
    from src.domain.net_connectivity import check_connectivity
    from src.domain.pcb_issues import issue_locations
    from src.adapters.design_configuration import design_rules
    from src.infrastructure.snapshots import verify_sources
    from shapely.geometry import Point, box

    issues=[i for i in result.get("issues",[]) if i.get("category")=="深度制造检查"]
    opens=[i for i in issues if i.get("field")=="net_open"]
    merged=attach_brd_deep_result(dict(items=[],issues=[dict(category="native",code="KEEP")]),result)
    fields=[p for p in result.get("problem_locations",[]) if p.get("field")=="net_open"]
    checks=dict(
        p1_brd_deep_issue_queue=bool(opens) and all(i in merged["issues"] for i in opens)
            and any(i.get("code")=="KEEP" for i in merged["issues"]),
        p1_brd_deep_members=bool(opens) and all(set(i["member_ids"])=={
            p["finding_id"] for p in issue_locations(i,merged["problem_locations"],with_coordinates=False)} for i in opens),
        p2_deep_issue_analysis_status=bool(fields) and all(i["status"]=="warn_limit" for i in opens)
            and all(p["status"]=="warn_limit" for p in fields),
    )
    bundle=design_rules()
    source=dict(path=bundle[1],sha256=bundle[3],type="file")
    verify_sources([source])
    checks["p1_internal_design_rules_bound"]=source in result.get("input_fingerprints",[])
    shape=box(-1,-1,1,1)
    films=[dict(name=name,role="copper",status="parsed",copper_index=index,geometry_wkb=shape.wkb_hex,
                records=[dict(geometry_wkb=shape.wkb_hex,polarity="P",refdes=ref,pin="1",net="GND")])
           for name,index,ref in (("TOP",1,"R1"),("BOTTOM",4,"R2"))]
    layout=dict(films=films,copper_layer_count=4,logical_nets=dict(GND=[dict(refdes="R1",pin="1"),dict(refdes="R2",pin="1")]),
                holes=[dict(id="V1",plated=True,start_layer=1,end_layer=4,net="GND",geometry_wkb=Point(0,0).buffer(.2).wkb_hex)])
    copper,terminals,barrels,logical=_connectivity_inputs(layout)
    graph=check_connectivity(copper,terminals,barrels,logical)
    checks["p2_sparse_span_keeps_real_contact"]=(barrels[0]["layers"]==["TOP","BOTTOM"]
        and not any(f["check_key"]=="net_open" for f in graph["findings"]))
    checks["p2_sparse_span_retains_gap"]=not graph["complete"] and any("跨度缺少铜层图形" in g for g in graph["gaps"])
    unknown=deepcopy(layout)
    unknown["holes"][0]["plated"]=None
    graph=check_connectivity(*_connectivity_inputs(unknown))
    checks["p2_unknown_plating_never_joined"]=any(f["check_key"]=="net_open" for f in graph["findings"])
    return checks
