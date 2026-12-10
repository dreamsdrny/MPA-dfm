"""Literal, traceable joint evidence appendix for every workbook presentation."""
from src.adapters.review_report import _sheet, _record
from src.domain.joint_labels import joint_label


def append_joint_sheets(book, result):
    joint = (result or {}).get("joint_analysis")
    if not joint:
        return book
    for title, rows, headers, keys in (
        ("联合来源身份", joint.get("sources", []),
         ["来源ID", "格式", "文件", "内容指纹", "BRD哈希", "本轮导出", "板号版本/Step声明"],
         ("id", "kind", "path", "fingerprints", "source_brd_sha256", "native_run", "declaration")),
        ("联合来源配准", joint.get("registrations", []),
         ["来源ID", "参考ID", "产品身份", "配准状态", "变换", "锚点数", "最大残差mm", "依据"],
         ("source_id", "reference_id", "product_status", "status", "transform", "anchors", "max_residual_mm", "note")),
        ("联合分析核对", joint.get("checks", []),
         ["检查", "状态", "对象/层", "量测", "要求", "单位", "来源ID", "证据ID", "完成", "说明"],
         ("rule", "status", "scope", "measured", "required", "unit", "source_ids", "evidence_id", "complete", "note")),
        ("跨文件对象映射", joint.get("object_mappings", []),
         ["对象ID", "类型", "身份", "状态", "来源ID", "缺少来源", "重复来源", "冲突原值", "原始观察"],
         ("object_id", "kind", "key", "status", "source_ids", "missing_sources", "duplicate_sources", "conflicts", "observations")),
        ("联合厂商能力", (result or {}).get("joint_capability_assessment", {}).get("rows", []),
         ["项目", "来源", "量测/输入", "限值", "单位", "状态", "条款路径", "完成", "证据基准", "缺少资料", "板厂", "规则版本", "规则SHA256"],
         ("label", "source", "measured", "required", "unit", "status", "capability_paths", "complete", "basis", "missing", "factory", "rule_revision", "rule_sha256"))):
        if title in book.sheetnames:
            continue
        ws = _sheet(book, title, headers, [24]*(len(headers)-1)+[90])
        for row in rows:
            # WKB can be huge and is already preserved in the JSON run snapshot.
            # Excel stores identity/field evidence, not duplicated copper bytes.
            values = [row.get(k) for k in keys]
            if title == "联合分析核对":values[0] = joint_label(row.get("rule"))
            if title == "跨文件对象映射":
                values[-1] = _observations(row.get("observations", []))
            _record(ws, values)
    return book


def _observations(rows):
    return [{k: ({key: value for key, value in v.items() if key not in ("geometry_wkb", "records", "outline", "polygon")} if k == "record" and isinstance(v, dict) else v)
             for k, v in row.items() if k != "geometry_wkb"} for row in rows]
