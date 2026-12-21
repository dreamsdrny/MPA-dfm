"""Presentation families across layers/sources; never merge geometry ownership."""
from copy import deepcopy
import re


FIELDS = {"gerber_silk_mask": "丝印到阻焊开窗", "silkscreen_to_mask": "丝印到阻焊开窗",
    "gerber_silk_width": "丝印线宽", "gerber_copper_spacing": "铜层线距",
    "gerber_trace_width": "铜层线宽", "gerber_copper_width": "铜层线宽",
    "layer_min_line_width": "铜层线宽", "layer_min_spacing": "铜层线距",
    "gerber_copper_neck": "铜层窄颈候选", "layer_neck_width": "铜层窄颈候选",
    "gerber_mask_bridge": "阻焊桥", "gerber_mask_web": "阻焊桥",
    "pcba_package_match": "零件与焊盘封装匹配", "pcba_gasket_pad_width": "Gasket焊盘宽度",
    "pcba_heel_max": "矩形引脚后跟过长", "pcba_shield_via": "屏蔽罩焊盘内Via",
    "pcba_missing_pad": "SMT焊盘缺失", "pcba_colay": "Co-lay共焊盘与方向风险",
    "assembly_laser_design":"二维码镭射框设计", "assembly_thermal_ground_pad":"散热接地焊盘焊接风险",
    "assembly_component_edge":"零件距离板边过近", "assembly_test_pad_clearance":"测试点盘到器件焊盘边沿间距",
    "assembly_panel_marks":"Panel板Mark点信息", "assembly_silk_smd":"丝印到SMD焊盘间距",
    "smd_paste_coverage":"SMD焊盘锡膏覆盖"}


def consolidate_report_families(entries):
    """One queue row per geometry problem; keep every original member/limit."""
    from src.adapters.review_report import _members
    from src.domain.finding_identity import value_key
    output, groups = [], {}
    ranks = {"危险": 0, "critical": 0, "高": 1, "high": 1, "中": 2, "medium": 2, "低": 3, "low": 3}
    states = {"fail": 0, "warn_limit": 1, "review": 1, "打开": 1, "info": 2, "pass": 3}
    for original in entries:
        entry = deepcopy(original)
        fields = {r.get("field") for r in _members(entry)} | {entry.get("field")}
        family = next((FIELDS[f] for f in FIELDS if f in fields), None)
        # Other engine fields also represent one review topic, even when a
        # layer/source/limit produced a separate underlying decision group.
        # BOM has its own reason-aware presentation adapter below this layer.
        if not family and "BOM" not in str(entry.get("label", "")):
            real_fields = fields - {None, ""}
            if len(real_fields) == 1:
                from src.domain.pcb_issues import LAYER_TOKEN
                family = re.sub(r"\s+", " ", LAYER_TOKEN.sub(" ", str(entry.get("label", "")))).strip()
        if not family:
            label = re.sub(r"（[^）]*层[^）]*）", "", str(entry.get("label", ""))).strip()
            if "丝印到阻焊开窗" in label or "丝印到开窗" in label:
                family = "丝印到阻焊开窗"
        if not family or entry.get("scope") != "PCB":
            output.append(entry)
            continue
        # Missing-data notices never inherit a defect's FAIL or disappear into
        # the actionable queue. Underlying per-position limits remain separate.
        gap = entry.get("report_notice") is True or entry.get("status") in ("info", "missing", "unconfigured")
        key = (entry["scope"], family, gap)
        if key not in groups:
            groups[key] = dict(entry, label=family, members=[], summary_family=family, family_sources=[], family_layers=[])
            output.append(groups[key])
        group = groups[key]
        for member in _members(entry):
            row = deepcopy(member)
            for name in ("source_id", "coordinate_frame_id", "coordinate_system", "source", "layer", "unit", "rule_id", "limit_id", "rule_sha256", "field", "decision_scope", "measurement_basis"):
                if not row.get(name) and entry.get(name):
                    row[name] = entry[name]
            if "status" not in row and entry.get("members"):
                row["member_status_inherited"]=True
            row.setdefault("status", entry.get("status"))
            row.setdefault("required", row.get("applied_limit", row.get("capability",
                entry.get("required", entry.get("capability")))))
            row.setdefault("reason", entry.get("description", ""))
            row.setdefault("rule", entry.get("label", ""))
            row.setdefault("picture", entry.get("picture", False))
            group["members"].append(row)
            if states.get(row.get("status"), 1) < states.get(group.get("status"), 1):
                group["status"] = row["status"]
            for name, target in (("source", "family_sources"), ("layer", "family_layers")):
                value = (row.get(name) or row.get("side", "")) if name == "layer" else row.get(name)
                if value and value not in group[target]:
                    group[target].append(value)
        if ranks.get(entry.get("severity"), 9) < ranks.get(group.get("severity"), 9):
            group["severity"] = entry["severity"]
        if states.get(entry.get("status"), 1) < states.get(group.get("status"), 1):
            group["status"] = entry["status"]
        group["picture"] = group.get("picture", False) or entry.get("picture", False)
    for group in groups.values():
        unique = {}; original_count = len(group["members"])
        for row in group["members"]:
            # Exact payload only. Equal XY, matching IDs or equal refdes alone
            # are never enough: another source/limit/state is real evidence.
            unique.setdefault(value_key(row), row)
        group["members"] = list(unique.values())
        group["repeated_records"] = original_count - len(group["members"])
        notice = group.get("report_notice") is True or group.get("status") in ("info", "missing", "unconfigured")
        if notice:
            # A data gap/observation already carries its own accurate record
            # count and examples; do not replace it with "1条原始记录" just
            # because its members have no coordinates.
            description = str(group.get("description") or "")
        else:
            description = (f"{group['summary_family']}：同类问题仅汇总一次；{len(group['members'])}条原始记录，"
                f"涉及{len(group['family_layers'])}个层/面、{len(group['family_sources'])}个来源。全部层面、坐标、来源、限值和原状态见本Issue页。"
                "同坐标的不同来源记录保留，不代表可叠加或已证明同版。"
                + (f"完全相同的重复记录折叠{group['repeated_records']}条；原始完整快照未改动。" if group["repeated_records"] else ""))
        group.update(count=len(group["members"]) if not notice else max(len(group["members"]), group.get("count", 0)),
            record_count=len(group["members"]), layer=" / ".join(group["family_layers"]),
            description=description)
        if notice:
            reasons = list(dict.fromkeys(str(row.get("reason") or row.get("note") or "未提供依据") for row in group["members"]))
            if reasons:
                group["description"] += "\n" + "\n".join(reasons)
    return output
