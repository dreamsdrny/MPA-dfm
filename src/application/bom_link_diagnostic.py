"""Source/frozen acceptance for layered BOM links; never edits customer inputs."""
from pathlib import Path


def check_bom_links(*, bom_path="", native_snapshot="", odb_path="", step=None):
    import json
    from src.application.version import BUILD_ID
    from src.domain.brd_bom_rules import compare_brd_bom
    from src.domain.bom_association import associate_material
    from src.infrastructure.snapshots import capture_sources, verify_sources
    bom=dict(rows=[dict(refdes="J1",part_number="IPN",manufacturer_part_number="MPN"),
                        dict(refdes="PCB1",description="PCB,Board")],
             nonplacement_rows=[dict(description="PCBA,Assembly",source_row=5)],
             input_fingerprints=[dict(path="synthetic-bom",sha256="synthetic")])
    native=dict(components=[dict(refdes="J1",footprint="CONN",side="TOP",x_mm=0,y_mm=0)])
    comparison=compare_brd_bom(bom,native,inventory_complete=True)
    checks=dict(sparse_bom_associated=comparison["refdes_matched"]==comparison["matched"]==1,
                nonplacement_not_issue=comparison["nonplacement_total"]==2 and not comparison["findings"],
                no_fake_material_pass=comparison["rows"][0]["verification"]["material"]=="unverified",
                no_fake_geometry_pass=comparison["rows"][0]["physical_model"]["compatibility"]=="unverified",
                explicit_conflict=bool(associate_material(dict(part_number="P1"),dict(part_number="P2"))["conflicts"]),
                zero_coordinate_preserved=comparison["rows"][0]["x_mm"]==0)
    result=dict(build_id=BUILD_ID,checks=checks,scope="BOM位号/料号关联，无CAM几何前置；不证明物理模型兼容或制造放行")
    if bom_path:
        from src.application.smt_bom import inspect_bom, compare_bom
        parsed=inspect_bom(bom_path)
        sources=list(parsed["input_fingerprints"])
        if native_snapshot:
            sources+=capture_sources([native_snapshot])
            payload=json.loads(Path(native_snapshot).read_text(encoding="utf-8"))
            payload=payload.get("native_extraction") or payload
            design=dict(_input_brd=payload["source_brd"],_native_payload=payload,_brd_sha256=payload["source_brd_sha256"])
            actual=compare_bom(parsed,design)
            sources+=actual["brd_input_fingerprints"]
            result["brd"]=actual
        if odb_path:
            from src.adapters.odb_reader import read_odb_inventory
            from src.application.pcb_materials import _bom_manufacturing
            sources+=capture_sources([odb_path])
            data=read_odb_inventory(odb_path,step)
            if data.get("status")=="needs_step":raise ValueError("BOM核对需明确ODB++ Step")
            imported=dict(kind="odb",source=str(Path(odb_path).resolve()),sources=capture_sources([odb_path]),data=data)
            container={};_bom_manufacturing(container,parsed,imported)
            result["odb"]=container["manufacturing_bom_analysis"]
            checks["odb_inventory_only"]=not data["films"] and data["render_scope"]=="component_inventory_only"
        if not native_snapshot and not odb_path:
            raise ValueError("真实BOM验收需指定原生快照或ODB++清单")
        verify_sources(sources)
        result["input_fingerprints"]=sources
        result["source_unchanged"]=True
    result["valid"]=all(checks.values())
    return result
