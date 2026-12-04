"""Re-run supplier checks with verified same-product stackup evidence only.

This creates separate derived analyses. Original source-local missing fields and
conflicts are never erased and a donor's native object coordinates are not copied.
"""
from copy import deepcopy

from src.infrastructure.cancellation import checkpoint
from src.infrastructure.snapshots import verify_sources


def evaluate_verified_stackups(evidence, joint, settings, progress=None):
    from src.application.deep_manufacturing import analyze_deep_source, DeepRequest
    from src.domain.pcb_joint import layer_map
    progress = progress or (lambda _: None)
    verified = {r["source_id"]: r for r in joint.get("registrations", [])
                if r["status"] == "verified" and r.get("product_status") == "verified"}
    donor = next((s for s in evidence if s["kind"] == "brd" and s["id"] in verified and s["data"].get("stackup")), None)
    if donor is None:
        return []
    stackup = donor["data"]["stackup"]
    count = donor["data"].get("layer_count")
    if type(count) is not int or count <= 0 or len(stackup) != count or {r.get("index") for r in stackup} != set(range(1, count+1)):
        return [dict(source_id=donor["id"], status="review", note="供体BRD叠构层序不完整，禁止互补")]
    outcomes = []
    for source in evidence:
        checkpoint()
        if source["kind"] not in ("odb", "gerber", "ipc2581") or source["id"] not in verified:
            continue
        if source["data"].get("stackup"):
            continue  # Its explicit values, including conflicts, own this scope.
        if any(row.get("status") == "fail" and row.get("rule") in ("joint_copper_equivalence", "joint_stackup", "joint_profile")
               and source["id"] in row.get("source_ids", []) for row in joint.get("checks", [])):
            outcomes.append(dict(source_id=source["id"], donor_source_id=donor["id"], status="review", note="该来源已有明确铜/叠构/板框冲突，不执行资料互补"))
            continue
        mapping_source = deepcopy(source)
        if mapping_source["kind"] == "gerber":
            mapping_source["data"].setdefault("layer_count", count)
        mapping, missing = layer_map(mapping_source)
        if missing or set(mapping.values()) != set(range(1, count+1)):
            outcomes.append(dict(source_id=source["id"], donor_source_id=donor["id"], status="review", note="接收来源缺完整唯一铜层映射，不借用BRD叠构"))
            continue
        verify_sources(source["fingerprints"])
        verify_sources(donor["fingerprints"])
        donor_design = donor["data"].get("analyzed_design", {})
        design = dict(stackup=deepcopy(stackup), layer_count=count, copper_um=donor_design.get("copper_um"),
                      board_name=donor_design.get("board_name", ""))
        # Board size, hole policies, pads and all native XY ownership stay out.
        # Registered copper layer sequence is the only transferable relation.
        imported = dict(kind=source["kind"], source=source["path"], sources=source["fingerprints"], data=deepcopy(source["data"]))
        options = {k: deepcopy(v) for k, v in settings.get("options", {}).items() if k in
                   ("scan_limits", "object_rules", "copper_balance", "configuration_sources")}
        options.setdefault("scan_limits", dict(max_candidates=10000, max_findings=2000))
        request = DeepRequest(source["path"], source["kind"], step=source["data"].get("selected_step"),
                              factory=settings["factory"], board_type=settings["board_type"], level=settings["level"], design=design, options=options)
        progress("联合板厂评估：使用已验证BRD逐层叠构检查 "+source["kind"].upper()+" / "+source["path"])
        try:
            payload = analyze_deep_source(imported, request, progress)
            outcomes.append(dict(source_id=source["id"], donor_source_id=donor["id"], status="checked", result=payload["result"],
                note="同版/配准及全部铜层对应后，仅借用明确BRD叠构；设计铜厚不是成品实测，原来源缺口仍保留"))
        except (ValueError, OSError, ArithmeticError) as exc:
            verify_sources(source["fingerprints"])
            verify_sources(donor["fingerprints"])
            outcomes.append(dict(source_id=source["id"], donor_source_id=donor["id"], status="incomplete", note=str(exc)))
        verify_sources(source["fingerprints"])
        verify_sources(donor["fingerprints"])
    return outcomes
