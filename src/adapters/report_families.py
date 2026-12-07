"""Presentation families across layers/sources; never merge geometry ownership."""
from copy import deepcopy
import re


FIELDS = {"gerber_silk_mask": "丝印到阻焊开窗", "silkscreen_to_mask": "丝印到阻焊开窗",
    "gerber_silk_width": "丝印线宽", "gerber_copper_spacing": "铜层线距"}


def consolidate_report_families(entries):
    """One queue row per geometry problem; keep every original member/limit."""
    from src.adapters.review_report import _members
    output, groups = [], {}
    ranks = {"危险": 0, "critical": 0, "高": 1, "high": 1, "中": 2, "medium": 2, "低": 3, "low": 3}
    states = {"fail": 0, "warn_limit": 1, "review": 1, "打开": 1, "info": 2, "pass": 3}
    for original in entries:
        entry = deepcopy(original)
        fields = {r.get("field") for r in _members(entry)} | {entry.get("field")}
        family = next((FIELDS[f] for f in FIELDS if f in fields), None)
        if not family:
            label = re.sub(r"（[^）]*层[^）]*）", "", str(entry.get("label", ""))).strip()
            if "丝印到阻焊开窗" in label or "丝印到开窗" in label:
                family = "丝印到阻焊开窗"
        if not family or entry.get("scope") != "PCB":
            output.append(entry)
            continue
        key = (entry["scope"], family)
        if key not in groups:
            groups[key] = dict(entry, label=family, members=[], summary_family=family, family_sources=[], family_layers=[])
            output.append(groups[key])
        group = groups[key]
        for member in _members(entry):
            row = deepcopy(member)
            for name in ("source_id", "coordinate_frame_id", "coordinate_system", "source", "layer", "unit", "rule_id", "limit_id", "rule_sha256"):
                if not row.get(name) and entry.get(name):
                    row[name] = entry[name]
            row.setdefault("status", entry.get("status"))
            row.setdefault("required", row.get("applied_limit", row.get("capability",
                entry.get("required", entry.get("capability")))))
            row.setdefault("reason", entry.get("description", ""))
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
        group.update(count=len(group["members"]), record_count=len(group["members"]),
            layer=" / ".join(group["family_layers"]),
            description=f"{group['summary_family']}：同类问题仅汇总一次；{len(group['members'])}条原始记录，"
                f"涉及{len(group['family_layers'])}个层/面、{len(group['family_sources'])}个来源。全部层面、坐标、来源、限值和原状态见本Issue页。"
                "同坐标的不同来源记录保留，不代表可叠加或已证明同版。")
    return output
