from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SEVERITIES = ("CRITICAL", "MAJOR", "MINOR", "INFO")


@dataclass
class Finding:
    rule_id: str
    category: str
    severity: str
    code: str
    description: str
    evidence: str
    impact: str
    recommendation: str
    requires_human_approval: bool = False
    finding_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "code": self.code,
            "description": self.description,
            "evidence": self.evidence,
            "impact": self.impact,
            "recommendation": self.recommendation,
            "requires_human_approval": self.requires_human_approval,
        }


def assign_finding_ids(findings: list[Finding]) -> list[Finding]:
    for index, finding in enumerate(findings, start=1):
        finding.finding_id = f"F{index:03d}"
    return findings
