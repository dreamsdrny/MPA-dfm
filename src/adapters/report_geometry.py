"""Resolve layer aliases only inside one verified coordinate owner."""
import re


def select_picture_layers(candidates, entry):
    target = str(entry.get("layer") or "").casefold()
    count = max((r.get("copper_index") or 0 for r in candidates), default=0)
    copper = [r for r in candidates if str(r.get("role", "")).startswith("copper")]
    # Old snapshots lack metadata: explicit copper role suffixes remain usable.
    for r in copper:
        match = re.fullmatch(r"copper_l(\d+)", str(r.get("role", "")).casefold())
        if match:count = max(count, int(match[1]))
    def aliases(row):
        role = str(row.get("role", "")).casefold()
        names = {str(row.get("name", "")).casefold(), role}
        index = row.get("copper_index")
        side = str(row.get("side") or "").lower()
        if role == "copper" and index:
            names.add(f"copper_l{index}")
            if index == 1:names.add("copper_top")
            if index == count:names.add("copper_bottom")
        if role == "copper_top":names.add("copper_l1")
        if role == "copper_bottom" and count:names.add(f"copper_l{count}")
        if role in ("mask", "paste", "silkscreen", "coverlay") and side in ("top", "bottom"):
            names.add(role+"_"+side)
        return names
    matched = [r for r in candidates if target in aliases(r)]
    # Source-member path is exact identity, not a filename/bbox similarity guess.
    if not matched and entry.get("source"):
        member_key=lambda value:str(value).replace("\\", "/").casefold()
        matched = [r for r in candidates if member_key(r.get("path")) == member_key(entry["source"]) and r.get("role") != "outline"]
    if not matched:
        return []  # Never return an outline-only fallback for a missing copper layer.
    field=str(entry.get("field") or "")
    side="bottom" if "bottom" in target else "top" if "top" in target or target=="copper_l1" else ""
    for row in matched:
        index=row.get("copper_index")
        if not side and index:side="top" if index==1 else "bottom" if index==count else ""
        if not side:side=str(row.get("side") or "").lower()
        if row.get("role") in ("mask", "paste", "silkscreen", "coverlay"):
            row_side = str(row.get("side") or "").lower()
            if row_side in ("top", "bottom"):row["role"] += "_"+row_side
    if not side and any(str(row.get("role", "")).endswith("_bottom") for row in matched):side="bottom"
    if not side and any(str(row.get("role", "")).endswith("_top") for row in matched):side="top"
    companions=[]
    if "mask" in field or "paste" in field or field=="design_silk_on_pad":
        for row in candidates:
            names=aliases(row)
            if side and ("copper_"+side in names or "mask_"+side in names and "mask" in field):
                if row not in matched:companions.append(row)
    if field in ("design_smd_pad_hole", "pcba_shield_via"):
        for row in candidates:
            if row.get("role") != "drill":continue
            index=1 if side=="top" else count if side=="bottom" else None
            start,end=row.get("start_layer"),row.get("end_layer")
            if index and start is not None and end is not None and not start<=index<=end:continue
            companions.append(row)
    return sorted(matched+companions,key=lambda r:0 if str(r.get("role", "")).startswith("copper") else 1)+[
        r for r in candidates if r.get("role") == "outline" and r not in matched]
