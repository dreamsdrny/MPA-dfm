"""Collect current-run exports only, verify hashes, delegate pure comparison."""
from src.adapters.manufacturing_export import verify_export_manifest
from src.domain.export_consistency import compare_export_snapshot


def reconcile_native_exports(manifest, design, native, geometry=None, options=None):
    from src.infrastructure.isolated import isolated_call
    return isolated_call(__name__, "_reconcile_native_exports", (manifest, design, native, geometry, options), timeout=180)


def _reconcile_native_exports(manifest, design, native, geometry=None, options=None):
    verify_export_manifest(manifest)
    options = options or {}
    if type(options.get("native_odb_alignment_confirmed", False)) is not bool:
        raise ValueError("native_odb_alignment_confirmed必须为明确布尔值")
    snapshot = dict(stages=manifest["stages"], manifest_path=manifest["manifest_path"], errors=[], gerber_copper={}, nc_holes=[])
    films = (geometry or {}).get("films", [])
    ambiguous = set()
    for film in films:
        if film["role"].startswith("copper") and film.get("copper_index"):
            index = film["copper_index"]
            if index in snapshot["gerber_copper"] or index in ambiguous:
                snapshot["errors"].append(f"Gerber L{index}角色重复")
                snapshot["gerber_copper"].pop(index, None)
                ambiguous.add(index)
            else:
                snapshot["gerber_copper"][index] = film["geometry"].wkb_hex
    gerber_aligned = bool(films) and all(f.get("brd_alignment") is True for f in films)
    snapshot["alignment_confirmed"] = gerber_aligned and options.get("native_odb_alignment_confirmed") is True
    snapshot["nc_alignment_confirmed"] = gerber_aligned
    if native.get("source_brd_sha256") == manifest["brd_sha256"]:
        from copy import deepcopy
        native = deepcopy(native)
        by_ref, property_conflicts = {}, set()
        for obj in native.get("components", []):
            by_ref.setdefault(str(obj.get("refdes", "")).strip().upper(), []).append(obj)
        for prop in native.get("objects", {}).get("properties", []):
            matches = by_ref.get(str(prop.get("refdes", "")).strip().upper(), [])
            if len(matches) == 1 and prop.get("part_number"):
                obj = matches[0]
                ref = str(obj.get("refdes", "")).strip().upper()
                if ref in property_conflicts:
                    continue
                if obj.get("part_number") and str(obj["part_number"]).strip().upper() != str(prop["part_number"]).strip().upper():
                    snapshot["errors"].append("BRD属性料号冲突，不选择权威值："+str(obj.get("refdes")))
                    obj["part_number"] = ""
                    property_conflicts.add(ref)
                else:
                    obj["part_number"] = prop["part_number"]
    odb_stage = manifest["stages"]["odb"]
    if odb_stage["status"] == "exported":
        try:
            from src.adapters.odb_reader import parse_odb
            odb = parse_odb(odb_stage["path"], step=options.get("native_odb_step"))
            if odb["status"] == "needs_step":
                raise ValueError("本轮ODB++包含多个step，需明确native_odb_step")
            copper, conflicts = {}, set()
            for f in odb["films"]:
                if f["role"] == "copper" and f["status"] == "parsed":
                    index = f["copper_index"]
                    if index in copper or index in conflicts:
                        conflicts.add(index)
                        copper.pop(index, None)
                        snapshot["errors"].append(f"ODB++ L{index}铜角色重复")
                    else:
                        copper[index] = f["geometry_wkb"]
            snapshot["odb"] = dict(source=odb_stage["path"], components=odb["component_records"],
                component_complete=odb["component_complete"], copper_layer_count=odb["copper_layer_count"], copper=copper)
        except (ValueError, OSError) as exc:
            snapshot["errors"].append("ODB++一致性解析："+str(exc))
    drill = manifest["stages"]["drill"]
    if drill["status"] == "exported":
        from src.adapters.manufacturing_export import native_drill_metadata
        from src.adapters.drill_reader import read_drill
        metadata = native_drill_metadata(manifest, gerber_aligned)
        for path in drill["files"]:
            from pathlib import Path
            try:
                for hole in read_drill(path, metadata[Path(path).name])["holes"]:
                    point = hole["geometry"].centroid
                    snapshot["nc_holes"].append(dict(x_mm=point.x, y_mm=point.y, diameter_mm=hole["diameter_mm"]))
            except (ValueError, OSError) as exc:
                snapshot["errors"].append("NC一致性解析："+str(exc))
    result = compare_export_snapshot(native or {}, design, snapshot)
    result.update(source_brd_sha256=manifest["brd_sha256"], manifest_path=manifest["manifest_path"])
    verify_export_manifest(manifest)
    return result


def attach_export_consistency(result, consistency):
    result["export_consistency"] = consistency
    for row in consistency["checks"]:
        result.setdefault("geometry_coverage", []).append(dict(rule=row["check_key"], layer=row["scope"],
            status="partial" if row["status"] == "pass" else "incomplete" if row["status"] == "fail" else "missing",
            note=row["note"], required_data="仅当前可比范围；见导出一致性记录", source=row["source"]))
        if row["status"] == "fail":
            result.setdefault("items", []).append(dict(category="导出一致性", item=row["check_key"], field=row["check_key"],
                status="fail", design=row["measured"], capability=row["capability"], unit="", source="本轮原生导出",
                message=row["note"]+"；范围："+row["scope"]))
            from src.domain.pcb_issues import make_issue
            result.setdefault("issues", []).append(make_issue("EXPORT-"+str(len(result.get("issues", []))+1),
                "导出一致性", row["check_key"], "高", row["note"]+"；范围："+row["scope"]))
    if consistency["status"] != "pass":
        result.setdefault("release_blockers", []).append("同源导出一致性存在差异或缺少可比证据，见逐项记录")
    return result
