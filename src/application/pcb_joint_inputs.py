"""Build serializable joint evidence from selected inputs and verified native exports."""
from copy import deepcopy
from pathlib import Path

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import capture_sources, verify_sources
from src.domain.finding_identity import identity


def source_record(record, result=None):
    result = result or {}
    kind, path = record["kind"], record["source"]
    data = deepcopy(record.get("data", {}))
    sources = deepcopy(record["sources"])
    if kind == "brd":
        native = result.get("native_extraction") or {}
        objects = native.get("objects") or {}
        components = deepcopy(native.get("components", []))
        properties = {}
        for row in objects.get("properties", []):
            properties.setdefault(str(row.get("refdes", "")).upper(), []).append(row)
        for component in components:
            values = properties.get(str(component.get("refdes", "")).upper(), [])
            if len(values) == 1:
                for field in ("footprint", "part_number", "value"):
                    if not component.get(field):
                        component[field] = values[0].get(field)
            # Repeated property records stay observations, not an arbitrary
            # first value. Domain graphs retain them for explicit conflict review.
            component["property_observations"] = values
        data = dict(components=components, pins=objects.get("pins", []), pads=objects.get("pads", []),
                    holes=objects.get("holes", []), stackup=result.get("analyzed_design", {}).get("stackup", []),
                    components_complete=native.get("components_complete") is True,
                    pins_complete=objects.get("complete", {}).get("pins") is True,
                    layer_count=result.get("analyzed_design", {}).get("layer_count"), unit=native.get("unit"),
                    analyzed_design=deepcopy(result.get("analyzed_design", {})),
                    object_completeness=objects.get("complete", {}), warnings=native.get("warnings", []))
        from src.infrastructure.snapshots import fingerprint
        native_sources = {r.get("source") for r in data["pins"]+data["pads"]+data["holes"]+list(objects.get("properties", [])) if r.get("source")}
        for native_source in sorted(native_sources):
            sources.append(fingerprint(native_source))
        if objects.get("board_outline"):
            from shapely.geometry import Polygon
            data["profile"] = dict(geometry_wkb=Polygon(objects["board_outline"]).wkb_hex, status="parsed")
        for name in ("pins", "pads", "holes"):
            data[name] = [dict(row, source=row.get("source") or path) for row in data[name]]
    elif kind == "gerber":
        from src.application.deep_manufacturing import _gerber_layout
        data = _gerber_layout(path)
        # NC is decoded with exactly the same explicit metadata as the geometry
        # checks. Neither extension nor diameter establishes plating or span.
        from src.adapters.gerber_input import staged_gerbers
        from src.adapters.drill_reader import drill_files, read_drill
        with staged_gerbers(path) as folder:
            for drill in drill_files(folder):
                checkpoint()
                try:
                    parsed = read_drill(drill, record.get("drills", {}).get(drill.name, {}))
                    for hole in parsed["holes"]:
                        shape = hole.pop("geometry")
                        data["holes"].append(dict(hole, geometry_wkb=shape.wkb_hex, x_mm=shape.centroid.x, y_mm=shape.centroid.y))
                except (ValueError, OSError, SyntaxError) as exc:
                    data["warnings"].append("NC联合回读："+str(exc))
    elif kind == "bom":
        data = dict(rows=data.get("rows", []), warnings=data.get("warnings", []))
    if kind in ("odb", "ipc2581"):
        data["parse_warnings"] = list(data.get("warnings", []))
    if kind == "odb":
        from src.domain.feature_ownership import surviving_features
        import re
        for film in data.get("films", []):
            if film["role"] != "drill":
                continue
            for feature, shape in surviving_features(film):
                if feature.get("polarity") != "P":
                    continue
                symbol = feature.get("symbol", "")
                round_hole = bool(re.fullmatch(r"r\d+(?:\.\d+)?", symbol, re.I))
                plated = {"plated":True,"non_plated":False,"via":True}.get(str(feature.get("attributes", {}).get(".drill", "")).lower())
                data.setdefault("holes", []).append(dict(id=film["name"]+":"+str(feature["index"]),
                    geometry_wkb=shape.wkb_hex, x_mm=shape.centroid.x, y_mm=shape.centroid.y,
                    diameter_mm=shape.bounds[2]-shape.bounds[0] if round_hole else None,
                    plated=plated, process=None, start_layer=film.get("start_layer"), end_layer=film.get("end_layer"),
                    net=feature.get("net", ""), source=film.get("source")))
            film["joint_holes_projected"] = True
    if kind == "gerber":
        data.setdefault("parse_warnings", []).extend(w for w in data.get("warnings", []) if w.startswith("NC联合回读"))
    return dict(id=identity("joint-source-", [kind, path, sources, data.get("selected_step")]), kind=kind, path=path,
                fingerprints=sources, data=data, source_brd_sha256=record.get("native_run_brd_sha256"),
                native_run=bool(record.get("native_run_brd_sha256")))


def collect_joint_inputs(records, results, bom_path="", progress=None, native_odb_step=None):
    records = deepcopy(records)
    progress = progress or (lambda _: None)
    evidence, fingerprints, errors = [], [], []
    scheduled = {str(Path(r["source"]).resolve()).casefold() for r in records}
    pending = [(record, results.get(record["source"], {})) for record in records]
    for record in records:
        if record["kind"] != "brd":
            continue
        result = results.get(record["source"], {})
        native = result.get("native_extraction") or {}
        digest = native.get("source_brd_sha256")
        manufacturing = result.get("manufacturing_export") or {}
        auxiliary = result.get("brd_auxiliary_export") or {}
        if manufacturing:
            from src.adapters.manufacturing_export import verify_export_manifest
            verify_export_manifest(manufacturing)
            for artifact in manufacturing.get("artifacts", []):
                fingerprints.extend(capture_sources([artifact["path"]]))
        verify_sources(auxiliary.get("artifacts", []))
        if digest and (digest != result.get("input_brd_sha256") or any(
                m and (m.get("brd_sha256") or m.get("source_brd_sha256")) != digest for m in (manufacturing, auxiliary))):
            raise ValueError("联合分析原生导出与当前BRD哈希不一致")
        if auxiliary.get("source_brd"):
            fingerprints.extend(capture_sources([auxiliary["source_brd"]]))
        for manifest, stages in ((manufacturing, (("gerber", "gerber"), ("odb", "odb"))),
                                 (auxiliary, (("ipc356", "ipc356"),))):
            for stage, kind in stages:
                entry = manifest.get("stages", {}).get(stage, {})
                if entry.get("status") != "exported":
                    errors.append(dict(source=record["source"], stage=stage, note=entry.get("error") or "该原生导出阶段未取得产物"))
                    continue
                path = entry.get("path") if kind != "gerber" else entry.get("directory")
                if not path or not digest:
                    errors.append(dict(source=record["source"], stage=stage, note="缺本轮导出路径或BRD哈希绑定"))
                    continue
                key = str(Path(path).resolve()).casefold()
                if key in scheduled:
                    for existing, _ in pending:
                        if str(Path(existing["source"]).resolve()).casefold() == key:
                            existing["native_run_brd_sha256"] = digest
                    continue
                scheduled.add(key)
                try:
                    metadata_error = None
                    if kind == "ipc356":
                        from src.application.pcb_materials import import_supplement
                        imported = import_supplement(path, kind)
                    else:
                        from src.application.deep_manufacturing import import_deep_source
                        # Gerber will be fully decoded once below in the bounded
                        # joint reader. A second import preview is not evidence.
                        imported = (dict(kind=kind,source=str(Path(path).resolve()),sources=capture_sources([path]),data={})
                                    if kind == "gerber" else import_deep_source(path, kind, native_odb_step))
                    if imported.get("status") == "needs_step":
                        errors.append(dict(source=path, stage=stage, note="原生导出包含多个Step，联合检查须明确选择"))
                        continue
                    imported["native_run_brd_sha256"] = digest
                    if kind == "gerber":
                        from src.adapters.manufacturing_export import native_drill_metadata
                        try:
                            imported["drills"] = native_drill_metadata(manufacturing, False)
                        except (ValueError, OSError) as exc:
                            imported["drills"] = {}
                            metadata_error = str(exc)
                        # NC files are in a distinct export stage, not implicitly
                        # discovered beside the selected Gerber folder.
                        if not metadata_error:
                            imported["native_nc"] = manufacturing.get("stages", {}).get("drill", {})
                        else:
                            errors.append(dict(source=path, stage="joint_nc_metadata", note=metadata_error))
                    pending.append((imported, {}))
                except (ValueError, OSError, SyntaxError) as exc:
                    errors.append(dict(source=path, stage=stage, note=str(exc)))
    for record, result in pending:
        checkpoint()
        verify_sources(record["sources"])
        progress("联合证据回读："+record["kind"].upper()+" / "+record["source"])
        try:
            from src.infrastructure.isolated import isolated_call
            source = isolated_call(__name__,"source_record",(record,result),timeout=180)
            if record["kind"] == "brd":
                native = result.get("native_extraction") or {}
                source["source_brd_sha256"] = native.get("source_brd_sha256")
            if record.get("native_nc", {}).get("status") == "exported":
                from src.adapters.drill_reader import read_drill
                copper = [f for f in source["data"].get("films", []) if f["role"].startswith("copper")]
                nc_aligned = bool(copper) and all(f.get("native_zero_transform") is True for f in copper)
                if not nc_aligned:
                    errors.append(dict(source=record["source"], stage="joint_nc_alignment", note="NC零原点与Gerber偏移/旋转/镜像关系未完整证明；NC不挂接到该铜图"))
                for path in record["native_nc"].get("files", []) if nc_aligned else []:
                    try:
                        parsed = read_drill(path, record["drills"].get(Path(path).name, {}))
                        for hole in parsed["holes"]:
                            shape = hole.pop("geometry")
                            source["data"]["holes"].append(dict(hole, geometry_wkb=shape.wkb_hex, x_mm=shape.centroid.x, y_mm=shape.centroid.y))
                        source["fingerprints"].extend(capture_sources([path]))
                    except (ValueError, OSError, SyntaxError) as exc:
                        errors.append(dict(source=path, stage="joint_nc_readback", note=str(exc)))
            evidence.append(source)
            fingerprints.extend(source["fingerprints"])
        except (ValueError, OSError, SyntaxError) as exc:
            verify_sources(record["sources"])
            errors.append(dict(source=record["source"], stage="joint_readback", note=str(exc)))
        verify_sources(record["sources"])
    if bom_path:
        from src.application.smt_bom import inspect_bom
        bom = inspect_bom(bom_path)
        evidence.append(source_record(dict(kind="bom", source=str(Path(bom_path).resolve()), sources=bom["input_fingerprints"], data=bom)))
        fingerprints.extend(bom["input_fingerprints"])
    for result in results.values():
        if result.get("manufacturing_export"):
            from src.adapters.manufacturing_export import verify_export_manifest
            verify_export_manifest(result["manufacturing_export"])
        verify_sources(result.get("brd_auxiliary_export", {}).get("artifacts", []))
    verify_sources(fingerprints)
    return evidence, fingerprints, errors


def bind_declarations(evidence, contract):
    """A declaration never survives changed bytes, a changed Step, or unused paths."""
    from src.domain.pcb_registration import validate_contract
    contract = validate_contract(deepcopy(contract))
    lookup = {str(Path(s["path"]).resolve()).casefold(): s for s in evidence}
    for entry in contract["sources"]:
        source = lookup.get(str(Path(entry["path"]).resolve()).casefold())
        if source is None:
            raise ValueError("联合合同引用未导入来源："+entry["path"])
        actual = next((f["sha256"] for f in source["fingerprints"] if str(Path(f["path"]).resolve()).casefold() == str(Path(entry["path"]).resolve()).casefold()), None)
        if actual != entry["sha256"]:
            raise ValueError("联合合同来源哈希失效："+entry["path"])
        step = source["data"].get("selected_step")
        if step and entry.get("step") != step:
            raise ValueError("联合合同Step与实际选择不一致："+entry["path"])
        if not step and entry.get("step"):
            raise ValueError("当前格式没有Step，合同不得虚构Step："+entry["path"])
        source["declaration"] = entry
    return contract
