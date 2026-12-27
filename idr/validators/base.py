from __future__ import annotations

from typing import Any

from ..findings import Finding


def make_finding(
    category: str,
    severity: str,
    code: str,
    description: str,
    evidence: str,
    impact: str,
    recommendation: str,
    rule_id: str = "",
    requires_human_approval: bool = False,
) -> Finding:
    return Finding(
        rule_id=rule_id,
        category=category,
        severity=severity,
        code=code,
        description=description,
        evidence=evidence,
        impact=impact,
        recommendation=recommendation,
        requires_human_approval=requires_human_approval,
    )


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def fmt_number(value: Any, digits: int = 6) -> str:
    return f"{round(float(value), digits):g}"


def is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
