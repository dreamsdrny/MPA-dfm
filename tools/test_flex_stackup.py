"""Rigid/Flex cross-section in UI and workbook share explicit material facts."""
from copy import deepcopy
import json
from unittest.mock import patch

import pytest

from src.domain.stackup_visual import build_visual, material_layers


def copper():
    return [dict(index=1, name="TOP", copper_um=18, outer=True, source="synthetic BRD"),
            dict(index=2, name="BOTTOM", copper_um=18, outer=True, source="synthetic BRD")]


def materials():
    return [dict(kind="coverlay",side="TOP",material="PI",thickness_um=12.5,source="synthetic layer table"),
            dict(kind="adhesive",side="TOP",thickness_um=15,source="synthetic layer table"),
            dict(kind="dielectric",after_layer=1,material="PI",thickness_um=25,source="synthetic layer table"),
            dict(kind="adhesive",side="BOTTOM",thickness_um=15,source="synthetic layer table"),
            dict(kind="coverlay",side="BOTTOM",material="PI",thickness_um=12.5,source="synthetic layer table"),
            dict(kind="stiffener",side="BOTTOM",material="FR4",thickness_um=200,scope="connector J1 only",source="synthetic stiffener drawing")]


def test_flex_without_material_facts_does_not_reuse_rigid_soldermask_or_guess_pi():
    rigid=build_visual(copper())
    flex=build_visual(copper(),board_type="flex")
    assert rigid["board_type_label"] == "硬板 Rigid"
    assert flex["board_type_label"] == "软板 FLEX"
    assert sum(b["kind"] == "mask" for b in rigid["bands"]) == 2
    assert not any(b["kind"] == "mask" for b in flex["bands"])
    unknown=[b for b in flex["bands"] if b["kind"] != "copper"]
    assert all(b["thickness_um"] is None and not b.get("material") and b["schematic"] for b in unknown)
    assert not any(b["kind"] == "stiffener" for b in flex["bands"])


def test_actual_coverlay_adhesive_pi_and_local_stiffener_preserve_order_and_sources():
    data=materials(); before=deepcopy(data)
    visual=build_visual(copper(),board_type="flex",material_stackup=data)
    assert [b["kind"] for b in visual["bands"]] == ["coverlay","adhesive","copper","dielectric","copper","adhesive","coverlay","stiffener"]
    assert visual["bands"][3]["material"] == "PI" and visual["bands"][3]["thickness_um"] == 25
    assert visual["bands"][-1]["scope"] == "connector J1 only"
    assert not any(b.get("schematic") for b in visual["bands"])
    assert data == before


@pytest.mark.parametrize("row", [dict(kind="coverlay",after_layer=1),dict(kind="adhesive",after_layer=2),
    dict(kind="coverlay",side="TOP",thickness_um=12.5),dict(kind="dielectric",after_layer=1,thickness_um=True,source="x"),
    dict(kind="stiffener",side="BOTTOM",thickness_um=200,source="x"),dict(kind="dielectric",side="TOP",thickness_um=float("nan"),source="x")])
def test_invalid_or_unlocated_materials_are_not_accepted(row):
    with pytest.raises(ValueError):material_layers([row],2)


def test_single_layer_flex_substrate_requires_explicit_side():
    visual=build_visual(copper()[:1],board_type="flex")
    assert any("单层软板基膜位置未提供" in note for note in visual["notes"])
    visual=build_visual(copper()[:1],board_type="flex",material_stackup=[dict(kind="dielectric",side="BOTTOM",material="PI",thickness_um=25,source="synthetic")])
    assert any(b["kind"] == "dielectric" and b["side"] == "BOTTOM" for b in visual["bands"])


def test_explicit_flex_soldermask_is_not_overridden_with_coverlay():
    visual=build_visual(copper(),board_type="flex",material_stackup=[dict(kind="mask",side="TOP",source="flex mask drawing")])
    top=[b for b in visual["bands"] if b.get("side") == "TOP"]
    assert [b["kind"] for b in top] == ["mask"]


def test_imported_stack_preserves_board_type_materials_and_source_fingerprint(tmp_path):
    from src.application.pcb_inputs import import_stackup
    p=tmp_path/"flex.json"
    p.write_text(json.dumps(dict(board_type="flex",layer_count=2,board_thickness_mm=.106,stackup=copper(),material_stackup=materials())))
    data=import_stackup(p,"2","")
    assert data["board_type"] == "flex" and len(data["material_stackup"]) == 6 and data["input_fingerprints"]
    assert data["board_thickness_mm"] == .106
    with pytest.raises(ValueError,match="层数"):
        import_stackup(p,"4","")


def test_extracta_explicit_non_copper_types_keep_sequence_and_real_units(tmp_path):
    from tools.test_extracta import view_file
    from src.adapters.extracta import parse_material_layers
    rows=[dict(LAYER_SORT=i,LAYER_SUBCLASS=name,LAYER_TYPE=kind,LAYER_MATERIAL=mat,LAYER_THICKNESS=t,
               LAYER_CONDUCTOR="YES" if kind == "CONDUCTOR" else "NO",LAYER_STACKUP_NAME="MAIN")
        for i,(name,kind,mat,t) in enumerate((("CVL-T","COVERLAY","PI",".0125"),("TOP","CONDUCTOR","COPPER",".018"),
            ("PI-CORE","DIELECTRIC","PI",".025"),("BOTTOM","CONDUCTOR","COPPER",".018"),("CVL-B","COVERLAY","PI",".0125")),1)]
    p=view_file(tmp_path/"layers.out","layers",rows,unit="mm")
    data=parse_material_layers(p)
    assert [r["kind"] for r in data] == ["coverlay","dielectric","coverlay"]
    assert data[0]["thickness_um"] == 12.5 and data[1]["after_layer"] == 1


def test_ui_board_type_toggle_refreshes_same_copper_without_manual_refresh():
    import tkinter as tk
    from tools.tk_env import tk_unavailable
    from src.ui.dfm_params import ParamPanel
    from src.ui.stackup_view import StackupView
    try:root=tk.Tk()
    except tk.TclError as exc:
        if tk_unavailable(exc):pytest.skip(str(exc))
        raise
    root.withdraw()
    try:
        panel=ParamPanel(root,lambda:None,lambda:None,unified=True)
        view=StackupView(root);view.pack();panel.bind_stackup_view(view)
        panel.stackup=copper();panel.entries["layer_count"].set("2")
        assert view.visual["board_type"] == "rigid"
        panel.board_type.set("flex")
        assert view.visual["board_type"] == "flex" and "软板" in view.summary.get()
        assert not any(b["kind"] == "mask" for b in view.visual["bands"])
        panel.material_stackup=materials();panel._refresh_stackup()
        band=next(b for b in view.visual["bands"] if b["kind"] == "stiffener")
        with patch.object(view,"on_select") as callback:
            view._clicked(band)
            callback.assert_not_called()
        assert "connector J1" in view.detail.get()
        panel.entries["layer_count"].set("invalid")
        assert view.visual["layer_count"] == 0 and "已清除旧剖面" in view.detail.get()
        panel.entries["layer_count"].set("2")
        assert view.visual["layer_count"] == 2
        design=panel.read_design()
        assert design["material_stackup"] and design["board_type"] == "flex"
        panel.reset_design()
        assert not panel.material_stackup
    finally:root.destroy()


@pytest.mark.parametrize("kind",["rigid","flex"])
def test_excel_section_and_picture_use_same_board_type(tmp_path,kind):
    from src.dfm_engine import analyze_design
    from src.application.reports import export_report
    from openpyxl import load_workbook
    from src.adapters.stackup_picture import render_stackup
    layers=materials() if kind == "flex" else [dict(kind="dielectric",after_layer=1,material="FR4",thickness_um=100,source="synthetic")]
    result=analyze_design(dict(layer_count=2,stackup=copper(),material_stackup=layers),board_type=kind)
    result_before=deepcopy(result)
    target=tmp_path/(kind+".xlsx")
    export_report("pcb",target,pcb=result)
    wb=load_workbook(target)
    ws=wb["叠构剖面"]
    assert ws["H1"].value.startswith("软板 FLEX" if kind == "flex" else "硬板 Rigid")
    assert len(ws._images) == 1
    all_values=[str(cell.value or "") for row in ws for cell in row]
    assert ("PI" in all_values) == (kind == "flex")
    if kind == "flex":assert "connector J1 only" in all_values
    wb.close()
    from PIL import Image
    with Image.open(render_stackup(copper(),board_type=kind,material_stackup=layers)) as picture:
        assert picture.width == 1180 and picture.height > 200
    assert result == result_before


def test_manual_material_stack_is_not_overwritten_by_native_enrichment():
    from src.application.brd_extraction import enrich_design
    design=dict(_stackup_manual=True,material_stackup=materials())
    payload=dict(status="partial",directory="synthetic",updates=dict(material_stackup=[]))
    result=enrich_design(design,payload)
    assert result["material_stackup"] == materials()


def test_previous_native_materials_are_cleared_when_current_extraction_is_missing():
    from src.application.brd_extraction import enrich_design
    result=enrich_design(dict(material_stackup=materials()),dict(status="unavailable",directory="synthetic",updates={}))
    assert result["material_stackup"] == []


def test_adhesive_only_between_copper_does_not_claim_known_substrate():
    visual=build_visual(copper(),board_type="flex",material_stackup=[dict(kind="adhesive",after_layer=1,thickness_um=15,source="synthetic")])
    assert any(b["kind"] == "dielectric" and b.get("schematic") for b in visual["bands"])


def test_report_keeps_real_board_thickness_and_image_aspect_ratio():
    from src.dfm_engine import analyze_design
    from src.adapters.pcb_report import build_dfm_workbook
    from src.adapters.stackup_picture import render_stackup
    from PIL import Image
    result=analyze_design(dict(layer_count=2,stackup=copper(),material_stackup=materials(),board_thickness=.106),board_type="flex")
    assert result["board_thickness_mm"] == .106
    wb=build_dfm_workbook(result)
    ws=wb["叠构剖面"]
    assert any(row[0] == "板厚 mm" and row[1] == .106 for row in ws.values)
    with Image.open(render_stackup(copper(),board_type="flex",board_thickness_mm=.106,material_stackup=materials())) as image:
        embedded=ws._images[0]
        assert embedded.width/embedded.height == pytest.approx(image.width/image.height)
    wb.close()


def test_report_hole_note_is_below_legend_and_not_on_top_of_it():
    from src.adapters.stackup_picture import render_stackup
    from PIL import ImageDraw
    calls=[]
    original=ImageDraw.ImageDraw.text
    def track(draw,xy,text,*args,**kwargs):
        calls.append((xy,str(text)))
        return original(draw,xy,text,*args,**kwargs)
    with patch.object(ImageDraw.ImageDraw,"text",track):
        render_stackup(copper(),board_type="flex",material_stackup=materials(),holes=dict(pth_span_count=1,npth_span_count=1))
    legend_y=next(xy[1] for xy,text in calls if text == "覆盖膜")
    hole_y=next(xy[1] for xy,text in calls if text.startswith("孔符号只表示"))
    note_y=next(xy[1] for xy,text in calls if text.startswith("· 覆盖膜/胶层"))
    assert hole_y >= legend_y+30 and note_y > hole_y


def test_material_extraction_rejects_multi_region_and_keeps_unknown_types_unknown(tmp_path):
    from src.adapters.extracta import parse_material_layers
    from tools.test_extracta import view_file
    rows=[dict(LAYER_SORT=i,LAYER_SUBCLASS="cvl_by_name_only",LAYER_TYPE="UNKNOWN",LAYER_MATERIAL="PI",LAYER_THICKNESS=".025",LAYER_CONDUCTOR="NO",LAYER_STACKUP_NAME=s)
          for i,s in ((1,"MAIN"),(2,"OTHER"))]
    p=view_file(tmp_path/"layers.out","layers",rows,unit="mm")
    with pytest.raises(ValueError,match="多区域"):
        parse_material_layers(p)
    rows[1]["LAYER_STACKUP_NAME"]="MAIN"
    view_file(p,"layers",rows,unit="mm")
    assert parse_material_layers(p) == []


@pytest.mark.parametrize("value", [True, -1, float("inf"), "0.1"])
def test_import_rejects_invalid_board_thickness(tmp_path,value):
    from src.application.pcb_inputs import import_stackup
    p=tmp_path/"stack.json"
    p.write_text(json.dumps(dict(layer_count=2,stackup=copper(),board_thickness_mm=value)))
    with pytest.raises(ValueError,match="板厚"):
        import_stackup(p,2,"")
