"""Layer aliases, genuine pad/hole witnesses and Chinese scope-only notices."""
from copy import deepcopy

import pytest
from PIL import Image
from shapely.geometry import box, Point

from src.adapters.issue_pictures import IssuePictureContext
from src.adapters.review_report import build_review_workbook, review_entries


def sample(old=False):
    layers=[dict(name="TOP",role="copper",side="",copper_index=1,source="board.tgz!/top/features",geometry_wkb=box(2,2,4,3).wkb_hex),
        dict(name="BOTTOM",role="copper",side="",copper_index=8,source="board.tgz!/bottom/features",geometry_wkb=box(6,6,8,7).wkb_hex),
        dict(name="SMT",role="mask",side="TOP",source="board.tgz!/smt/features",geometry_wkb=box(1.9,1.9,4.1,3.1).wkb_hex),
        dict(name="SMB",role="mask",side="BOTTOM",source="board.tgz!/smb/features",geometry_wkb=box(5.9,5.9,8.1,7.1).wkb_hex),
        dict(name="DRILL",role="drill",start_layer=1,end_layer=8,source="board.tgz!/drill/features",geometry_wkb=Point(7,6.5).buffer(.2).wkb_hex),
        dict(name="Profile",role="outline",source="board.tgz",geometry_wkb=box(0,0,10,10).wkb_hex)]
    if old:
        for row in layers:
            for k in ("side","copper_index","start_layer","end_layer"):row.pop(k,None)
    return dict(geometry_sources={"A":dict(kind="odb",path="board.tgz",coordinate_frame_id="A",step="PCB")},
        report_geometry_sources={"A":dict(coordinate_frame_id="A",layers=layers)})


def entry(**overrides):
    return dict(scope="PCB",field="design_smd_pad_hole",layer="copper_bottom",x_mm=7,y_mm=6.5,
        source_id="A",coordinate_frame_id="A",source="board.tgz!/bottom/features",**overrides)


@pytest.mark.parametrize("layer,source",[("copper_L1","top"),("copper_L8","bottom"),("copper_bottom","bottom"),("mask_top","smt"),("mask_bottom","smb")])
def test_layer_aliases_not_outline_only(layer,source):
    e=entry();e.update(layer=layer,source=f"board.tgz!/{source}/features",field="gerber_pad_mask_covered" if "mask" in layer else "profile_copper")
    layers=IssuePictureContext(sample())._layers(e)
    assert any(r["role"]!="outline" for r in layers)
    assert any(r["path"]==e["source"] for r in layers)


def test_old_snapshot_uses_exact_source_member_without_metadata():
    e=entry();e["source"]="BOARD.TGZ!\\bottom\\features"
    layers=IssuePictureContext(sample(old=True))._layers(e)
    assert layers and any(r["path"]=="board.tgz!/bottom/features" for r in layers)


def test_unknown_layer_never_falls_back_to_outline():
    pcb=sample();pcb["geometry_sources"]["A"]["kind"]="gerber"
    e=entry();e.update(layer="missing_layer",source="unknown")
    assert not IssuePictureContext(pcb).render(e)[0]


def test_wrong_owner_stays_unpictured():
    e=entry();e["coordinate_frame_id"]="B"
    assert not IssuePictureContext(sample()).render(e)[0]


def test_real_pad_hole_picture_has_copper_hole_and_local_zoom():
    e=entry();e.update(pad_geometry_wkb=box(6,6,8,7).wkb_hex,
        hole_geometry_wkb=Point(7,6.5).buffer(.2).wkb_hex,pin="7",refdes="U2")
    context=IssuePictureContext(sample())
    detail,note=context.render(e,size=(600,360))
    overview,_=context.render(e,mode="overview",size=(600,360))
    assert detail and overview and detail.getvalue()!=overview.getvalue()
    image=Image.open(detail).convert("RGB")
    colors=image.getcolors(600*360)
    assert any(rgb==(215,149,41) and count>300 for count,rgb in colors)
    assert any(rgb==(112,204,236) and count>10 for count,rgb in colors)
    assert "实际SMD铜盘" in note


@pytest.mark.parametrize("style",[None,"delivery_v2","delivery_v3"])
def test_scope_reviews_are_chinese_audit_not_defect_pages(style):
    rules=("product_identity","coordinate_registration","joint_native_object_scope","joint_electrical_scope","joint_parse_scope")
    pcb=dict(verdict="需复核",items=[],issues=[dict(code=str(i),rule=k,status="review",severity="中",description="当前资料不足",picture=False)
        for i,k in enumerate(rules)])
    before=deepcopy(pcb)
    book=build_review_workbook("pcb",pcb,board_meta=dict(report_style=style,report_layout="concise"))
    assert "Issue1" not in book
    audit="\n".join(str(c.value or "") for row in book["分析依据"] for c in row)
    assert all(t in audit for t in ("板号与版本","坐标对齐","BRD原生对象","开短路检查范围","解析范围"))
    assert "同名或同目录不能证明同版" in audit and "缺资料表示未完成" in audit
    assert pcb==before
    book.close()


def test_identity_conflict_is_not_removed_or_downgraded():
    pcb=dict(verdict="不通过",items=[],issues=[dict(code="J1",rule="product_identity",status="fail",severity="高",description="版本冲突")])
    entries=review_entries(pcb)
    assert entries[0]["status"]=="fail" and not entries[0].get("report_notice")
    book=build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v3"))
    assert "Issue1" in book and "板号与版本" in book["Issue summary"]["B2"].value
    book.close()


@pytest.mark.parametrize("order",[("review","fail"),("fail","review")])
def test_identity_conflict_cannot_merge_into_scope_notice(order):
    pcb=dict(verdict="不通过",items=[],issues=[dict(code=f"J{i}",rule="product_identity",field="product_identity",
        status=status,severity="高" if status=="fail" else "中",description="不同来源",source_id=str(i)) for i,status in enumerate(order)])
    book=build_review_workbook("pcb",pcb,board_meta=dict(report_style="delivery_v3"))
    assert "Issue1" in book and "不符合" in book["Issue summary"]["H2"].value
    audit="\n".join(str(c.value or "") for row in book["分析依据"] for c in row)
    assert "资料板号与版本一致性" in audit
    book.close()


def test_new_smd_finding_retains_pin_hole_shapes_and_span(tmp_path):
    from tools.test_pcb_geometry_checks import setup_films,pad_options,metadata
    from src.adapters.gerber_analysis import analyze_gerbers
    setup_films(tmp_path)
    (tmp_path/"holes.drl").write_text("M48\nMETRIC\nT01C0.3\n%\nT01\nX5.0Y5.0\nM30\n")
    options=pad_options();options["drills"]={"holes.drl":metadata()}
    pads=options["pad_geometry"]["pads"]
    pads[0].update(smd=True,refdes="U2",pin="7")
    pads[0]["outline"]=list(box(4.5,4.5,5.5,5.5).exterior.coords)
    result=analyze_gerbers(tmp_path,layer_count=2,geometry_options=options)
    rows=[r for r in result["checks"] if r["field"]=="design_smd_pad_hole"]
    assert rows and rows[0]["pin"]=="7"
    assert rows[0]["pad_geometry_wkb"] and rows[0]["hole_geometry_wkb"]
