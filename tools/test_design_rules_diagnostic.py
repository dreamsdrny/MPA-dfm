"""内部设计规则验收诊断：9类问题合成资料全检出、缺数据不放行、默认管线执行。"""
from src.application.design_rules_diagnostic import check_design_rules


def test_design_rules_acceptance_all_checks_pass():
    result = check_design_rules()
    assert result["valid"], result
    assert all(result["checks"].values())
    assert result["rule_sha256"] and result["effective_rules_sha256"]
    assert {"design_mask_edge", "design_silk_on_pad", "design_0201_pad_gap",
            "design_panel_flow_mark_missing"} <= set(result["pipeline_fields"])