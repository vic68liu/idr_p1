from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CATEGORY_SECTIONS = (
    ("Input & Data Quality Findings", ("INPUT_SCHEMA", "DATA_QUALITY")),
    ("Signal Conflict Findings", ("SIGNAL_CONFLICT",)),
    ("Risk Findings", ("RISK",)),
    ("Position Sizing Findings", ("POSITION_SIZING",)),
    ("Decision Logic Findings", ("DECISION_LOGIC",)),
    ("Verification Findings", ("VERIFICATION",)),
)


def _fmt(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{round(float(value), 6):g}"
    return str(value)


def _finding_block(finding: dict[str, Any]) -> list[str]:
    return [
        f"### {finding['finding_id']} — [{finding['severity']}] {finding['code']} ({finding.get('rule_id') or 'rule'})",
        "",
        f"- **Category:** {finding['category']}",
        f"- **Description:** {finding['description']}",
        f"- **Evidence:** {finding['evidence']}",
        f"- **Impact:** {finding['impact']}",
        f"- **Recommendation:** {finding['recommendation']}",
        f"- **Human approval required:** {_fmt(finding['requires_human_approval'])}",
        "",
    ]


def render_markdown(result: dict[str, Any]) -> str:
    metadata = result.get("metadata") or {}
    regime = result.get("market_regime") or {}
    confidence = result.get("confidence") or {}
    portfolio = result.get("portfolio_assessment") or {}
    risk_assessment = result.get("risk_assessment") or {}
    verification = result.get("verification") or {}
    findings = result.get("findings") or []
    proposals = result.get("proposed_actions") or []
    opportunities = result.get("asset_opportunities") or []
    scenarios = result.get("scenarios") or {}

    lines: list[str] = [
        "# Investment Decision & Risk Management Report",
        "",
        "## Executive Summary",
        "",
        f"- **Decision ID:** {result['decision_id']}",
        f"- **Analysis ID:** {result['analysis_id']}",
        f"- **Agent version:** {result['agent_version']} (phase {metadata.get('phase', 'P1')})",
        f"- **Decision timestamp:** {result['decision_timestamp']}",
        f"- **Decision status:** {result['decision_status']}",
        f"- **Risk gate:** {risk_assessment.get('status', 'N/A')}",
        f"- **Portfolio-specific risk approval:** {_fmt(portfolio.get('portfolio_specific_approval'))}",
        f"- **TAVA verification:** {verification.get('tava_status', 'PENDING')} (verified={_fmt(verification.get('verified'))})",
        f"- **Human approval required:** {_fmt(result['human_approval_required'])}",
        f"- **Issue counts:** critical={result['critical_issues']}, major={result['major_issues']}, minor={result['minor_issues']}, info={result.get('info_issues', 0)}",
        "",
        "> This report is decision support only. It is not an execution instruction; no action has been executed.",
        "",
        "## Market Regime",
        "",
        f"- **Classification:** {regime.get('classification', 'unknown')}",
        f"- **Confidence:** {_fmt(regime.get('confidence'))}",
        f"- **Unclear / conservative mode:** {_fmt(regime.get('is_unclear'))}",
        f"- **Recognized regime:** {_fmt(regime.get('known_regime'))}",
        "",
    ]
    regime_evidence = regime.get("evidence") or []
    if regime_evidence:
        lines.append("**Evidence:**")
        lines.append("")
        for item in regime_evidence:
            lines.append(f"- {item}")
        lines.append("")

    lines.extend(
        [
            "## Decision Confidence",
            "",
            f"- **Specialist consensus:** {_fmt(confidence.get('specialist_consensus'))}",
            f"- **Disagreements:** {_fmt(confidence.get('disagreement_count'))}",
            f"- **Conflicts including tensions:** {_fmt(confidence.get('conflict_count'))}",
            f"- **Confidence penalty:** {_fmt(confidence.get('confidence_penalty'))}",
            f"- **Decision confidence:** {_fmt(confidence.get('decision_confidence'))}",
            f"- **Regime confidence:** {_fmt(confidence.get('regime_confidence'))}",
            "",
            "## Asset Attractiveness",
            "",
        ]
    )
    if opportunities:
        lines.extend(
            [
                "| Asset | Class | Attractiveness | Classification | Proposed action |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for record in opportunities:
            lines.append(
                f"| {record.get('asset')} | {record.get('asset_class')} | "
                f"{_fmt(record.get('attractiveness_score'))} | {record.get('classification')} | "
                f"{record.get('proposed_action')} |"
            )
        lines.append("")
    else:
        lines.extend(["No scored assets are available.", ""])

    lines.extend(
        [
            "## Portfolio Assessment",
            "",
            f"- **Portfolio currency:** {_fmt(portfolio.get('currency'))}",
            f"- **Total value:** {_fmt(portfolio.get('total_value'))}",
            f"- **Position count:** {_fmt(portfolio.get('position_count'))}",
            f"- **Portfolio-specific risk approval:** {_fmt(portfolio.get('portfolio_specific_approval'))}",
            "",
        ]
    )
    exposures = portfolio.get("exposures_pct") or {}
    lines.extend(
        [
            f"- **Gross exposure:** {_fmt(exposures.get('gross'))}%",
            f"- **Equity exposure:** {_fmt(exposures.get('equity'))}%",
            f"- **Emerging-market exposure:** {_fmt(exposures.get('emerging_markets'))}%",
            "",
        ]
    )
    for title, key in (
        ("Single-asset exposure (%)", "single_asset"),
        ("Sector exposure (%)", "by_sector"),
        ("Currency exposure (%)", "by_currency"),
        ("Asset-class exposure (%)", "by_asset_class"),
    ):
        mapping = exposures.get(key) or {}
        if mapping:
            lines.append(f"**{title}:**")
            lines.append("")
            for name, value in mapping.items():
                lines.append(f"- {name}: {_fmt(value)}")
            lines.append("")

    metrics = portfolio.get("risk_metrics") or {}
    lines.extend(
        [
            "## Proposed Actions",
            "",
        ]
    )
    if proposals:
        lines.extend(
            [
                "| Action | Asset | Score | Risk-adjusted size % | Proposed size % | Risk status | Constraints |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for action in proposals:
            lines.append(
                f"| {action.get('action')} | {action.get('asset')} | "
                f"{_fmt(action.get('attractiveness_score'))} | "
                f"{_fmt(action.get('risk_adjusted_size_pct'))} | "
                f"{_fmt(action.get('proposed_size_pct'))} | {action.get('risk_status')} | "
                f"{', '.join(action.get('applied_constraints') or []) or 'none'} |"
            )
        lines.append("")
    else:
        lines.extend(["No proposed actions.", ""])

    lines.extend(["## Position Sizing Method", ""])
    sizing = risk_assessment.get("position_sizing_method") or {}
    for key, value in sizing.items():
        lines.append(f"- **{key}:** {_fmt(value)}")
    lines.append("")

    lines.extend(
        [
            "## Risk Analysis",
            "",
            f"- **Risk gate status:** {risk_assessment.get('status', 'N/A')}",
            f"- **Portfolio drawdown:** {_fmt(metrics.get('drawdown_pct'))}%",
            f"- **Max pairwise correlation:** {_fmt(metrics.get('max_pairwise_correlation'))}",
            f"- **Stress-testing status:** {_fmt(risk_assessment.get('stress_testing_status'))}",
            "",
        ]
    )
    breaches = risk_assessment.get("hard_limit_breaches") or []
    lines.append("### Hard Limit Breaches")
    lines.append("")
    if breaches:
        for breach in breaches:
            lines.append(
                f"- {breach.get('check')}: actual {_fmt(breach.get('actual'))} vs limit {_fmt(breach.get('limit'))} ({breach.get('rule_id')})"
            )
        lines.append("")
    else:
        lines.extend(["No hard limit breaches detected.", ""])

    checks = risk_assessment.get("limit_checks") or []
    lines.append("### Limit Checks")
    lines.append("")
    if checks:
        lines.extend(["| Check | Limit | Actual | Unit | Status |", "| --- | --- | --- | --- | --- |"])
        for record in checks:
            lines.append(
                f"| {record.get('check')} | {_fmt(record.get('limit'))} | "
                f"{_fmt(record.get('actual'))} | {record.get('unit')} | {record.get('status')} |"
            )
        lines.append("")
    else:
        lines.extend(["No risk limit checks were performed.", ""])

    lines.extend(["## Scenarios (P1 Provisional)", ""])
    if scenarios.get("provisional"):
        lines.extend(
            [
                "> Scenario generation is a provisional P1 baseline; full scenario intelligence is planned for P2.",
                "",
            ]
        )
    for scenario_key in ("bull", "base", "bear"):
        scenario = scenarios.get(scenario_key) or {}
        lines.extend(
            [
                f"### {scenario_key.title()} Scenario",
                "",
                f"- **Expected direction:** {scenario.get('expected_direction', 'N/A')}",
                "- **Assumptions:** " + "; ".join(scenario.get("assumptions") or []),
                "- **Catalysts:** " + "; ".join(scenario.get("catalysts") or []),
                "- **Main risks:** " + "; ".join(scenario.get("main_risks") or []),
                "- **Invalidation conditions:** "
                + "; ".join(scenario.get("invalidation_conditions") or []),
                "- **Monitoring indicators:** "
                + "; ".join(scenario.get("monitoring_indicators") or []),
                "",
            ]
        )

    lines.extend(["## Invalidation Conditions", ""])
    invalidation = result.get("invalidation_conditions") or []
    if invalidation:
        for item in invalidation:
            lines.append(f"- {item}")
        lines.append("")
    else:
        lines.extend(["None specified.", ""])

    lines.extend(["## Specialist Disagreements", ""])
    disagreements = result.get("disagreements") or []
    if disagreements:
        for item in disagreements:
            lines.append(
                f"- **{item['agents'][0]} vs {item['agents'][1]}:** {item['explanation']}"
            )
        lines.append("")
    else:
        lines.extend(["No specialist disagreements detected.", ""])

    lines.extend(
        [
            "## TAVA Verification",
            "",
            f"- **TAVA status:** {verification.get('tava_status', 'PENDING')}",
            f"- **Verification ID:** {_fmt(verification.get('verification_id'))}",
            f"- **Verified recommendation:** {_fmt(verification.get('verified'))}",
            "",
        ]
    )

    lines.extend(["## Findings", ""])
    if not findings:
        lines.extend(["No findings.", ""])
    else:
        for section_title, categories in CATEGORY_SECTIONS:
            selected = [finding for finding in findings if finding["category"] in categories]
            if not selected:
                continue
            lines.extend([f"### {section_title}", ""])
            for finding in selected:
                lines.extend(_finding_block(finding))

    lines.extend(["## Recommendations", ""])
    recommendations = result.get("recommendations") or []
    if recommendations:
        for index, recommendation in enumerate(recommendations, start=1):
            lines.append(f"{index}. {recommendation}")
        lines.append("")
    else:
        lines.extend(["No recommendations.", ""])

    lines.extend(
        [
            "## Human Approval Requirements",
            "",
            f"**Human approval required:** {_fmt(result['human_approval_required'])}",
            "",
        ]
    )
    if result.get("human_approval_required"):
        lines.extend(
            [
                "This output is a recommendation only. No trade or portfolio change may be executed without human approval.",
                "",
            ]
        )

    lines.extend(
        [
            "## Decision Metadata",
            "",
            f"- **Engine version:** {metadata.get('engine_version', 'unknown')}",
            f"- **Agent ID:** {metadata.get('agent_id', 'investment-decision-risk')}",
            f"- **Agent version:** {metadata.get('agent_version', '1.0')}",
            f"- **Phase:** {metadata.get('phase', 'P1')}",
            f"- **Deterministic:** {_fmt(metadata.get('deterministic', True))}",
            f"- **Execution mode:** {metadata.get('execution_mode', 'recommendation_only')}",
            "- **Config versions:** "
            + ", ".join(
                f"{key}={value}"
                for key, value in sorted((metadata.get("config_versions") or {}).items())
            ),
            "- **Provisional features:** "
            + (
                ", ".join(metadata.get("provisional_features") or [])
                if metadata.get("provisional_features")
                else "none"
            ),
            "",
            "End of Decision Report.",
            "",
        ]
    )
    return "\n".join(lines)


def write_reports(result: dict[str, Any], output_dir: str | Path) -> dict[str, Path]:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "decision_result.json"
    markdown_path = target / "decision_report.md"

    json_payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    markdown_payload = render_markdown(result)

    with open(json_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json_payload)
    with open(markdown_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown_payload)

    return {"json": json_path, "markdown": markdown_path}
