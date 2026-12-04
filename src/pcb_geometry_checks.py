"""Compatibility facade for supplemental geometry checks."""
from src.domain.pcb_geometry import supplemental_checks as _checks


def supplemental_checks(available, hole_records, outline, capability, layers, options, limits,
                        emit, pairs, coverage, errors):
    from src.adapters.object_configuration import object_rules
    from src.adapters.design_configuration import design_rules
    bundle = object_rules(options.get("object_rules"))
    design_bundle = design_rules(options.get("design_rules"))
    result = _checks(available, hole_records, outline, capability, layers, options, limits,
                     emit, pairs, coverage, errors, object_rule_bundle=bundle, design_rule_bundle=design_bundle)
    if object_rules(options.get("object_rules")) != bundle:
        raise ValueError("对象规则在分析期间变化，请重新分析")
    if design_rules(options.get("design_rules")) != design_bundle:
        raise ValueError("内部设计规则在分析期间变化，请重新分析")
    return result
