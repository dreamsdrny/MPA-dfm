"""Synthetic packaged acceptance of R19; no user board or CAD launch."""
import json
from pathlib import Path


def check_hole_process(output):
    from src.application.gerber_analysis import import_gerber, run_gerber_analysis, GerberAnalysisRequest
    from src.application.reports import export_report
    from src.domain.hole_manufacturing import scan_hole_manufacturing
    from shapely.geometry import Point
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Keep synthetic sources beside the acceptance record so report source
    # fingerprints remain verifiable after this command returns.
    folder = output.parent/(output.stem+"_films")
    folder.mkdir(exist_ok=True)
    header = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.1*%\nD10*\n"
    for suffix,function in (("gtl","Copper,L1,Top"),("g2","Copper,L2,Inr"),("g3","Copper,L3,Inr"),("gbl","Copper,L4,Bot")):
        (folder/("board."+suffix)).write_text(header+f"%TF.FileFunction,{function}*%\nX5200000Y5000000D03*\nM02*\n",encoding="ascii")
    for suffix in ("gts","gbs"):
        (folder/("board."+suffix)).write_text(header+"X5200000Y5000000D03*\nM02*\n",encoding="ascii")
    (folder/"holes.drl").write_text("M48\nMETRIC\nT01C0.1\nT02C0.3\n%\nT01\nX5.0Y5.0\nT02\nX5.32258Y5.0\nM30\n",encoding="ascii")
    options=dict(drills={"holes.drl":dict(plated=True,process="mechanical",start_layer=1,end_layer=4,
        alignment_confirmed=True,hole_attributes={"0":dict(kind="via",resin_filled=True),
                                                 "1":dict(kind="pin",resin_filled=False,is_large=True)})},
        hole_process_rules=dict(source="synthetic manufacturing acceptance only",large_hole_diameter_compensation_mm=.05,
                                inner_copper_min_mm=.2,overlap_policy="forbid_shared_volume"))
    (folder/"dfm_geometry.json").write_text(json.dumps(options),encoding="utf-8")
    info=import_gerber(folder)
    result=run_gerber_analysis(GerberAnalysisRequest(str(folder),tuple(info["input_fingerprints"]),dict(layer_count=4,copper_um=35)))
    resin=next(r for r in result["hole_measurements"] if r["rule"]=="resin_center")
    assert resin["status"]=="fail" and abs(resin["measured"]/.0254-12.7)<.0001
    inner=[r for r in result["hole_measurements"] if r["rule"]=="inner_copper"]
    assert {r["layer"] for r in inner}=={"L2","L3"} and all(r["status"]=="review" for r in inner)
    holes=[dict(id=key,geometry=Point(x,0).buffer(.1),kind="via",start_layer=start,end_layer=end,
                alignment_confirmed=True,source="synthetic",net="GND") for key,x,start,end in (("blind",0,1,3),("buried",.03,2,4))]
    overlap=scan_hole_manufacturing(holes,[],4,options)
    assert any(r["rule"]=="span_overlap" and r["status"]=="fail" for r in overlap["measurements"])
    report=output.with_name(output.stem+"_report.xlsx")
    export_report("pcb",report,pcb=result)
    from openpyxl import load_workbook
    wb=load_workbook(report,read_only=True)
    assert "孔工艺实测" in wb.sheetnames
    wb.close()
    return dict(valid=True,synthetic_data=True,real_board_tested=False,resin_distance_basis="center",
                measured_center_mil=resin["measured"]/.0254,minimum_center_mil=15,
                compensation_diameter_mm=resin["diameter_compensation_mm"],inner_layers=[r["layer"] for r in inner],
                unknown_net_stays_review=True,shared_depth_overlap_detected=True,releasable=result["releasable"],
                report=str(report),measurements=result["hole_measurements"])
