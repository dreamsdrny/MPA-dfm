"""Bounded manufacturing evidence collection, independent of scan algorithms.

This collector records local measurements, not a board-level release verdict.
Only a real geometry witness can produce a positioned finding.
"""
from src.domain.layout_geometry import ScanBudgetExceeded

TOLERANCE = .004


class ManufacturingEvidence:
    def __init__(self, limits, emit):
        self.limits = limits
        self.emit = emit
        self.measurements = []
        self.evidence = []

    def checkpoint(self):
        if len(self.evidence) >= self.limits.max_findings * 2:
            raise ScanBudgetExceeded("制造检查证据数量超预算，检查未完成")

    def record(self, key, label, film, actual, required, unit="mm", comparison="min", scope="", complete=False,
               point=None, note="", path="", source=""):
        self.checkpoint()
        if len(self.measurements) >= self.limits.max_findings:
            raise ScanBudgetExceeded("制造量测记录超预算，检查未完成")
        # Polygon approximation error must not relax document measurements.
        tolerance = TOLERANCE if unit == "mm" and (film is not None or point is not None) else 1e-9
        status = "review" if required is None else ("fail" if (actual < required-tolerance if comparison == "min" else actual > required+tolerance)
            else "warn_limit" if abs(actual-required) <= tolerance else "pass")
        # A sample document implies no coordinate. Never invent a (0,0) marker.
        has_point = point is not None or film is not None and not film["geometry"].is_empty
        point = point if point is not None else film["geometry"].representative_point() if has_point else None
        source = source or (film or {}).get("path", "")
        self.measurements.append(dict(check_key=key, item=label, layer=scope or (film or {}).get("role", ""),
            measured=actual, capability=required, unit=unit, status=status, source=source, note=note,
            capability_path=path, x_mm=point.x if point is not None else None, y_mm=point.y if point is not None else None, comparison=comparison))
        self.evidence.append(dict(check_key=key, label=label, scope=scope or (film or {}).get("role", ""), inspected=required is not None,
            available=True, complete=complete and required is not None, source=source, measured=actual,
            required_data="" if required is not None else "缺少板厂文件中明确数值/单位规则", note=note, capability_path=path))
        if required is not None and status in ("fail", "warn_limit") and has_point:
            witness = film or dict(role=scope or "文件实测", path=source, brd_alignment=False)
            self.emit(witness, point, label, "measured_"+key, actual, required, status, note, unit=unit,
                      check_key=key, capability_path=path, comparison="max" if comparison == "max" else "min")

    def absent(self, key, label, need, scope="", source=""):
        self.checkpoint()
        self.evidence.append(dict(check_key=key, label=label, scope=scope, inspected=False, complete=False,
                                  source=source, required_data=need, note=need))

    def result(self):
        return dict(measurements=self.measurements, evidence=self.evidence)
