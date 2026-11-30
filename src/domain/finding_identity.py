"""Stable identities shared by scans, legacy result adapters and report groups."""
import hashlib
import json
import math


def value_key(value):
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return ("invalid", str(value))
        return ("number", float(value))
    if isinstance(value, (list, tuple)):
        return tuple(value_key(v) for v in value)
    if isinstance(value, dict):
        return tuple(sorted((str(k), value_key(v)) for k, v in value.items()))
    return ("none",) if value is None else ("text", str(value))


def identity(prefix, values):
    raw = json.dumps(values, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return prefix + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def required_value(row):
    return row["required"] if "required" in row else row.get("capability")


def tag_finding(row):
    """Tags the actual finding at creation, before any label/group transformation."""
    if not row.get("rule_id"):
        row["rule_id"] = identity("rule-", row.get("field") or row.get("rule") or row.get("item"))
    if not row.get("limit_id"):
        row["limit_id"] = identity("limit-", [row["rule_id"], value_key(required_value(row)),
            row.get("unit", ""), row.get("comparison", ""), row.get("rule_sha256", "")])
    if not row.get("finding_id"):
        row["finding_id"] = identity("finding-", [row["rule_id"], row["limit_id"],
            {k: row.get(k) for k in ("layer", "source", "x_mm", "y_mm", "object_id", "other_object_id",
                                   "refdes", "pin", "other_refdes", "other_pin", "measured", "status")}])
    return row
