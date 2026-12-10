"""Human explanations only; stable engine keys and release decisions stay intact."""
JOINT_LABELS = {
    "product_identity": ("资料板号与版本一致性", "确认不同文件属于同一块板的同一版本；同名或同目录不能证明同版。"),
    "coordinate_registration": ("多来源坐标对齐", "核对单位、原点、旋转和镜像，防止把另一文件的图形画在错误位置。"),
    "joint_native_object_scope": ("BRD原生对象获取范围", "说明BRD引脚、焊盘和几何是否完整取得；其它制造文件不能自动替代原生全集。"),
    "joint_electrical_scope": ("联合开短路检查范围", "需同版且已对齐的网表、铜层及孔连接证据；缺资料表示未完成，不表示发现短路或已经通过。"),
    "joint_parse_scope": ("制造资料解析范围", "记录未支持或未完整解析的层与对象；仅是检查范围限制，不直接证明设计缺陷。"),
}


def joint_label(key):
    return JOINT_LABELS.get(key, (key, ""))[0]


def explain_joint_entry(entry):
    """Apply to a report-owned copy, including old analysis snapshots."""
    key = next((entry.get(k) for k in ("field", "check_key", "rule", "label") if entry.get(k) in JOINT_LABELS), None)
    if not key:
        return entry
    label, explanation = JOINT_LABELS[key]
    entry.update(label=label, rule=label, field=key, picture=False)
    entry["description"] = explanation + "\n本次情况：" + str(entry.get("description") or entry.get("note") or "见联合核对台账")
    entry["report_notice"] = entry.get("status") not in ("fail", "conflict")
    return entry


def is_report_notice(entry):
    if entry.get("status") in ("fail", "conflict"):
        return False
    return entry.get("report_notice") is True or entry.get("status") in ("info", "missing", "unconfigured")
