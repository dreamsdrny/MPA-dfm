"""Same-BRD export reconciliation. No BOM identities and no guessed alignment."""
from collections import defaultdict
from math import hypot, isfinite

from shapely import from_wkb


def compare_export_snapshot(native, design, snapshot):
    checks = []
    truncated = False

    def add(key, status, note, actual=None, required=None, source="", scope=""):
        nonlocal truncated
        if len(checks) >= 10000:
            truncated = True
            return
        checks.append(dict(check_key=key, status=status, note=note, measured=actual, capability=required,
                           source=source, scope=scope, complete=False))

    for kind, row in snapshot["stages"].items():
        add("export_source_"+kind, "pass" if row["status"] == "exported" else "review",
            "本轮相同BRD哈希的导出阶段/产物已核实" if row["status"] == "exported" else "该阶段未取得有效产物："+row["status"], source=snapshot["manifest_path"])
    odb = snapshot.get("odb") or {}
    count = design.get("layer_count")
    if count and odb.get("copper_layer_count"):
        add("brd_odb_layer_count", "pass" if count == odb["copper_layer_count"] else "fail",
            "BRD与本轮ODB++铜层数核对", odb["copper_layer_count"], count, odb.get("source", ""))
    else:
        add("brd_odb_layer_count", "review", "缺BRD明确铜层数或本轮ODB++解析结果")

    left, right = defaultdict(list), defaultdict(list)
    for row in native.get("components", []):
        left[str(row.get("refdes", "")).strip().upper()].append(row)
    for row in odb.get("components", []):
        right[str(row.get("refdes", "")).strip().upper()].append(row)
    if not left or not right:
        add("brd_odb_components", "review", "需当前BRD原生器件与本轮ODB++器件身份，不使用BOM补齐")
    else:
        for ref in sorted(set(left) | set(right)):
            a, b = left.get(ref, []), right.get(ref, [])
            if len(a) != 1 or len(b) != 1:
                complete = native.get("components_complete") is True and odb.get("component_complete") is True
                add("brd_odb_components", "fail" if complete else "review", ref+" 在BRD/ODB++缺失或重复；部分清单不能证明器件丢失", scope=ref)
                continue
            a, b = a[0], b[0]
            for field in ("side", "part_number"):
                av, bv = a.get(field), b.get(field)
                status = "review" if not av or not bv else "pass" if str(av).strip().upper() == str(bv).strip().upper() else "fail"
                add("brd_odb_"+field, status, ref+" 的"+field+"导出核对；缺属性不计一致", bv, av, b.get("source", ""), ref)
            if type(a.get("dnp")) is bool and a.get("dnp_explicit") is not False and b.get("dnp_explicit") is True:
                add("brd_odb_dnp", "pass" if a["dnp"] == b["dnp"] else "fail", ref+" 明确不贴状态导出核对", b["dnp"], a["dnp"], scope=ref)
            else:
                add("brd_odb_dnp", "review", ref+" 缺双方明确不贴状态，不计导出一致", scope=ref)
            if snapshot.get("alignment_confirmed") is True and all(type(r.get(k)) in (int, float) and isfinite(r[k]) for r in (a, b) for k in ("x_mm", "y_mm")):
                gap = hypot(a["x_mm"]-b["x_mm"], a["y_mm"]-b["y_mm"])
                add("brd_odb_origin", "fail" if gap > .004 else "pass", ref+" 明确同原点的器件放置坐标距离(mm)", gap, .004, scope=ref)
            elif snapshot.get("alignment_confirmed") is True:
                add("brd_odb_origin", "review", ref+" 未取得有效放置坐标，不计空间一致", scope=ref)
        if snapshot.get("alignment_confirmed") is not True:
            add("brd_odb_origin", "review", "需明确ODB++与BRD原点/旋转/镜像；相同BRD哈希不自动证明坐标对齐")

    gc, oc = snapshot.get("gerber_copper", {}), odb.get("copper", {})
    if snapshot.get("alignment_confirmed") is not True:
        add("gerber_odb_copper", "review", "Gerber/ODB++需明确坐标合同，未做自动平移或包围盒配准")
    else:
        for layer in sorted(set(gc) | set(oc)):
            if layer not in gc or layer not in oc:
                add("gerber_odb_copper", "review", "铜层缺失/角色不唯一，不能判整层一致", scope=str(layer))
                continue
            a, b = from_wkb(gc[layer]), from_wkb(oc[layer])
            equivalent = a.buffer(.004).covers(b) and b.buffer(.004).covers(a)
            add("gerber_odb_copper", "pass" if equivalent else "fail", "同原点对应铜层双向0.004mm几何包含核对；不是完整网络DRC", scope=str(layer))
        if not gc or not oc:
            add("gerber_odb_copper", "review", "缺完整可解析的对应铜层")

    expected = [h for h in native.get("objects", {}).get("holes", []) if h.get("drill_mm") is not None]
    observed = snapshot.get("nc_holes", [])
    if len(expected)*len(observed) > 2_000_000:
        add("brd_nc_holes", "review", "逐孔一致性候选超过预算，未检查；不将截断子集当通过")
    elif expected and observed and snapshot.get("nc_alignment_confirmed") is True:
        # Exact geometric identities only. Ambiguous matches remain review;
        # there is no nearest-hole inference or substitution of nominal IDs.
        for h in expected:
            matches = [o for o in observed if abs(o["diameter_mm"]-h["drill_mm"]) <= .004 and
                       hypot(o["x_mm"]-h["x_mm"], o["y_mm"]-h["y_mm"]) <= .004]
            add("brd_nc_holes", "pass" if len(matches) == 1 else "review", "BRD明确孔中心/工具孔径与NC逐孔核对；槽孔/未知跨度仍需复核",
                len(matches), 1, h.get("source", ""), str(h.get("id", "")))
        add("brd_nc_inventory", "review", "仅明确BRD孔与NC匹配子集；不以子集一致证明无额外孔、槽孔或全量完整")
    else:
        add("brd_nc_holes", "review", "需BRD实际孔径/中心、NC实际孔轮廓及原点确认，不从焊盘栈名字猜孔径")
    for error in snapshot.get("errors", []):
        add("export_parse", "review", error)
    if truncated:
        checks.append(dict(check_key="export_consistency_budget", status="review", note="一致性证据超过10000条预算；结果不完整", measured=None,
                           capability=None, source=snapshot["manifest_path"], scope="本轮", complete=False))
    return dict(checks=checks, status="fail" if any(c["status"] == "fail" for c in checks) else "review" if any(c["status"] == "review" for c in checks) else "pass",
                scope="本轮同源导出可比字段/几何，不证明完整Layout正确或制造放行", full_board_complete=False)
