from __future__ import annotations

from idr.engine import run_decision


def test_sample_decision_is_ready_and_deterministic(sample_analysis: dict, config: dict) -> None:
    first = run_decision(sample_analysis, config)
    second = run_decision(sample_analysis, config)
    assert first == second

    assert first["decision_id"] == "DEC-20261226-001"
    assert first["analysis_id"] == "ANALYSIS-001"
    assert first["agent_version"] == "1.0"
    assert first["decision_timestamp"] == "2026-12-26T09:30:00+08:00"
    assert first["decision_status"] == "READY_FOR_REVIEW"
    assert first["risk_assessment"]["status"] == "APPROVED"
    assert first["portfolio_assessment"]["portfolio_specific_approval"] is True
    assert first["human_approval_required"] is True
    assert first["findings"] == []
    assert first["critical_issues"] == 0
    assert first["major_issues"] == 0
    assert first["minor_issues"] == 0
    assert first["info_issues"] == 0
    assert first["recommendations"] == ["No corrective actions required."]
    assert first["learning_candidates"] == []
    assert first["rule_change_proposals"] == []

    assert first["verification"] == {
        "tava_status": "PENDING",
        "verification_id": None,
        "verified": False,
    }

    assert first["market_regime"]["classification"] == "disinflationary_growth"
    assert first["market_regime"]["confidence"] == 0.72
    assert first["market_regime"]["is_unclear"] is False
    assert first["confidence"]["specialist_consensus"] == 0.7017
    assert first["confidence"]["decision_confidence"] == 0.7017
    assert first["confidence"]["conflict_count"] == 0

    equities = first["asset_opportunities"][0]
    assert equities["asset"] == "global_equities"
    assert equities["attractiveness_score"] == 67.5
    assert equities["classification"] == "STRONGLY_ATTRACTIVE"
    assert equities["proposed_action"] == "PROPOSED_INCREASE"
    assert "macro_fundamentals" in equities["component_scores"]
    assert "macro_fundamentals" in equities["component_contributions"]

    assert len(first["proposed_actions"]) == 1
    action = first["proposed_actions"][0]
    assert action["action"] == "PROPOSED_INCREASE"
    assert action["risk_status"] == "APPROVED"
    assert action["base_size_pct"] == 12.5
    assert action["risk_adjusted_size_pct"] == 11.7188
    assert action["proposed_size_pct"] == 11.7188
    assert action["sizing_basis"]["volatility_scalar"] == 0.9375
    assert action["sizing_basis"]["conservative_regime_factor"] == 1.0
    assert action["applied_constraints"] == []

    exposure = first["portfolio_assessment"]["exposures_pct"]
    assert exposure["gross"] == 68.0
    assert exposure["equity"] == 24.0
    assert exposure["single_asset"]["SPY"] == 14.0
    assert exposure["by_currency"]["USD"] == 48.0
    assert exposure["by_currency"]["EUR"] == 20.0
    assert exposure["emerging_markets"] == 0.0

    assert all(check["status"] == "PASS" for check in first["risk_assessment"]["limit_checks"])
    assert first["risk_assessment"]["hard_limit_breaches"] == []
    assert first["risk_assessment"]["stress_testing_status"] == "P3_NOT_IMPLEMENTED"
    assert first["scenarios"]["provisional"] is True
    assert set(["bull", "base", "bear"]).issubset(first["scenarios"].keys())
    assert first["invalidation_conditions"]
    assert first["disagreements"] == []

    metadata = first["metadata"]
    assert metadata["phase"] == "P1"
    assert metadata["deterministic"] is True
    assert metadata["execution_mode"] == "recommendation_only"
    assert metadata["config_versions"] == {
        "rules": "1.0",
        "scoring": "1.0",
        "risk": "1.0",
        "portfolio": "1.0",
    }
    assert metadata["scoring_weights"]["macro_fundamentals"] == 20.0
    assert metadata["implemented_rule_ids"] == [
        "DR001",
        "DR002",
        "DR003",
        "DR004",
        "DR005",
        "DR006",
        "DR007",
        "DR008",
        "DR009",
        "DR010",
        "DR011",
        "DR012",
    ]
