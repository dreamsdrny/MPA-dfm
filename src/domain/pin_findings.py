"""Pin-first presentation, never a new manufacturing release decision.

Only explicit refdes/pin identities qualify. Equal XY alone is not identity;
different owners, units, limits, measurement bases or original states stay apart.
"""
from copy import deepcopy
from collections import Counter
import math

from src.domain.finding_identity import identity, value_key

INVALID = frozenset({"", "none", "null", "unknown", "未获取", "未知", "未提供", "?", "-", "—"})
FAMILIES = {
    "design_smd_pad_hole": ("smd_pad_hole", "SMD引脚焊盘内有孔"),
    "object_pad_mask_covered": ("pad_mask_covered", "引脚焊盘阻焊覆盖"),
    "gerber_pad_mask_covered": ("pad_mask_covered", "引脚焊盘阻焊覆盖"),
    "object_pad_spacing": ("pad_spacing", "引脚焊盘边沿间距"),
    "design_component_pad_spacing": ("pad_spacing", "引脚焊盘边沿间距"),
    "pcba_heel_max": ("heel_max", "引脚后跟延伸过长"),
    "assembly_silk_smd": ("silk_smd", "丝印到SMD引脚焊盘间距"),
    "pcba_missing_pad": ("missing_pad", "SMT引脚焊盘缺失"),
    "object_paste_bridge": ("paste_bridge", "锡膏开口跨多个引脚焊盘"),
}


def text(value):
    return "" if value is None else str(value).strip()


def has_pin(row):
    return all(not isinstance(row.get(k),bool) and text(row.get(k)).casefold() not in INVALID for k in ("refdes", "pin"))


def finite(value):
    if isinstance(value, bool):return False
    try:return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):return False


def required(row):
    return next((row[k] for k in ("applied_limit", "required", "capability", "requirement") if k in row), None)


def pin_findings(entries, geometry_sources=None):
    """Flatten report-owned groups to explicit pin records and conservative keys."""
    records={};other=[];exact_repeats=0;omitted=Counter()
    for entry in entries:
        for member in entry.get("members") or [entry]:
            row=deepcopy(member)
            if "status" not in row:
                row["status"]=entry.get("status", "info") if not entry.get("members") else "review"
            if row.get("member_status_inherited") is True:
                row["status"]="review"
            for k in ("scope", "field", "severity", "source_id", "coordinate_frame_id", "source",
                      "unit", "measurement_basis", "comparison", "decision_scope", "rule_sha256", "picture", "reference_only"):
                if k not in row and k in entry:row[k]=deepcopy(entry[k])
            row["original_status"]=row.get("status", "info")
            row["finding_label"]=entry.get("label") or row.get("item") or row.get("rule") or "未命名检查"
            row["report_category"]=entry.get("category") or row.get("category") or "其它检查范围"
            row["reason"]=row.get("note") or row.get("reason") or row.get("description") or entry.get("description") or "未提供逐Pin依据"
            row["suggestion"]=row.get("advice") or entry.get("suggestion") or "按当前器件/工艺要求核对后复测"
            row["measured"]=row.get("measured", row.get("actual", row.get("design")))
            row["required"]=required(row) if any(k in row for k in ("applied_limit", "required", "capability", "requirement")) else required(entry)
            # A second identified pin can be primary, but never invent the first.
            if not has_pin(row) and has_pin(dict(refdes=row.get("other_refdes"), pin=row.get("other_pin"))):
                for a,b in (("refdes","other_refdes"),("pin","other_pin"),("net","other_net"),("object_id","other_object_id")):
                    row[a],row[b]=row.get(b),row.get(a)
            status=row["original_status"]
            notice=entry.get("report_notice") or status in ("info", "missing", "unconfigured", "not_applicable", "pass")
            if not has_pin(row) or notice:
                row["presentation_reason"]="缺少明确位号/Pin，不能猜测最近引脚" if not has_pin(row) else "资料提示或已通过/不适用，不列为引脚缺陷"
                other.append(row);omitted[row["finding_label"]]+=1
                continue
            field=text(row.get("field") or row.get("rule_id") or row.get("item") or row["finding_label"])
            family,label=FAMILIES.get(field,(field,row["finding_label"]))
            row["pin_problem"]=label
            row["pin_identity"]=text(row["refdes"])+"."+text(row["pin"])
            row["other_pin_identity"]=(text(row.get("other_refdes"))+"."+text(row.get("other_pin"))) if has_pin(dict(refdes=row.get("other_refdes"),pin=row.get("other_pin"))) else text(row.get("other_object_id"))
            numeric=finite(row["measured"]) and finite(row["required"])
            located=finite(row.get("x_mm")) and finite(row.get("y_mm"))
            reference=row.get("reference_only") is True or row.get("decision_scope")=="review"
            # Unknown threshold/intent/coordinate evidence is NOT upgraded by the
            # parent group's worst status. Original per-record status always wins.
            owner_valid=True
            if geometry_sources and row.get('picture_owner')!='native_smt' and row.get('scope')!='SMT':
                owner=geometry_sources.get(row.get("source_id"),{})
                owner_valid=bool(owner) and owner.get("coordinate_frame_id")==row.get("coordinate_frame_id")
            confirmed=status=="fail" and numeric and located and bool(text(row.get("source"))) and not reference and owner_valid
            row["pin_verdict"]="已判不符合" if confirmed else "待工程复核"
            if status=="fail" and not confirmed:
                row["presentation_reason"]="原判定fail保留；逐Pin量测/限值/位置证据不足或仅参考，不在主表冒充已证实缺陷"
            else:row["presentation_reason"]="按原始逐Pin判定" if confirmed else "候选/工艺意图未确认，不能当作已证实缺陷"
            # Identical position and pin can still have different rules/objects.
            # Only identical semantics under an exact source owner can fold.
            owner=(row.get("source_id"),row.get("coordinate_frame_id"))
            key=(row.get("scope"),family,owner,text(row.get("source")),text(row.get("layer") or row.get("side")),
                 text(row["refdes"]).upper(),text(row["pin"]),text(row.get("other_refdes")).upper(),text(row.get("other_pin")),
                 text(row.get("object_id")),text(row.get("other_object_id")),value_key(row["measured"]),value_key(row["required"]),
                 row.get("unit"),status,row.get("measurement_basis"),row.get("comparison"),row.get("rule_sha256"),
                 row.get("net"),row.get("other_net"),row.get("mask_policy"),value_key(row.get("witness_mm")),
                 row.get("reference_only"),row.get("decision_scope"),value_key(row.get("x_mm")),value_key(row.get("y_mm")),
                 value_key(row.get("evidence_geometry")),row.get("pad_geometry_wkb"),row.get("hole_geometry_wkb"),
                 row["reason"],row.get("limit_id"))
            if key in records:
                merged=records[key];merged["duplicate_count"]+=1;exact_repeats+=1
                merged["original_ids"].append(row.get("finding_id") or row.get("code") or entry.get("code"))
                continue
            row["pin_record_id"]=identity("pin-",key)
            row["duplicate_count"]=0
            row["original_ids"]=[row.get("finding_id") or row.get("code") or entry.get("code")]
            records[key]=row
    # A silkscreen contour can generate many witnesses around a single pin.
    # One pin/topic/owner/limit/state is one review action, not 50 defect rows.
    # Its actual witness records remain fully available in the evidence table.
    topics={}
    for row in records.values():
        field=text(row.get("field") or row.get("rule_id") or row.get("item") or row["finding_label"])
        family=FAMILIES.get(field,(field,""))[0]
        key=(row.get("scope"),family,row.get("source_id"),row.get("coordinate_frame_id"),row.get("source"),
             row.get("layer") or row.get("side"),text(row["refdes"]).upper(),text(row["pin"]),
             text(row.get("other_refdes")).upper(),text(row.get("other_pin")),text(row.get("other_object_id")),
             value_key(row["required"]),row.get("unit"),row["original_status"],row.get("measurement_basis"),
             row.get("comparison"),row.get("rule_sha256"),row.get("limit_id"),row.get("reference_only"),
             row.get("decision_scope"),row.get("pin_verdict"),row.get("net"),row.get("other_net"),row.get("mask_policy"),
             row.get("object_id"))
        if key not in topics:
            topics[key]=dict(row,observations=[],pin_record_id=identity("pin-topic-",key))
        topics[key]["observations"].append(row)
    for group in topics.values():
        values=[float(r["measured"]) for r in group["observations"] if finite(r.get("measured"))]
        group["observation_count"]=len(group["observations"])
        group["measured_range"]=(min(values),max(values)) if values else None
        group["original_ids"]=[ident for r in group["observations"] for ident in r["original_ids"]]
        group["duplicate_count"]=sum(r["duplicate_count"] for r in group["observations"])
    ordered=sorted(topics.values(),key=lambda r:(text(r["refdes"]).upper(),text(r["pin"]),text(r["pin_problem"])))
    return dict(confirmed=[r for r in ordered if r["pin_verdict"]=="已判不符合"],
                candidates=[r for r in ordered if r["pin_verdict"]!="已判不符合"],other=other,
                non_pin_summary=dict(omitted),folded_records=exact_repeats,
                grouped_observations=len(records)-len(topics))
