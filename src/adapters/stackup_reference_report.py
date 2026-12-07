"""Display the BRD design layer table without pretending it is a fab coupon."""


def append_stackup_reference(wb, result):
    result = result or {}
    design = result.get("analyzed_design") or {}
    checked = result.get("brd_stackup_assessment")
    if not checked and result.get("input_brd"):
        from src.domain.stackup_reference import basic_stackup
        checked = basic_stackup(design)
    if not checked and not result.get("stackup_reference_assessment"):
        return
    from src.adapters.review_report import _sheet, _record
    checked = checked or result["stackup_reference_assessment"]
    ws = _sheet(wb, "BRD层数与Stack-up", ["序号", "铜层", "铜厚um", "来源", "基础核对 / 备注"], [10, 24, 16, 60, 95])
    _record(ws, ["层数", "", checked.get("count", checked.get("layer_count")), result.get("input_brd") or checked.get("source"), checked.get("note")])
    for row in checked.get("stackup") or design.get("stackup") or []:
        _record(ws, [row.get("index"), row.get("name"), row.get("copper_um"), row.get("source"),
            "BRD设计叠构，非成品实测；仅层数/层序/有效铜厚基础核对，不作复杂SI/压合判断"])
