from __future__ import annotations

import copy

import pytest

from idr.engine import run_decision


def _codes(result: dict) -> list[str]:
    return [finding["code"] for finding in result["findings"]]


def _findings(result: dict, code: str) -> list[dict]:
    return [finding for finding in result["findings"] if finding["code"] == code]


def _action(result: dict, asset: str) -> dict:
    return next(action for action in result["proposed_actions"] if action["asset"] == asset)


def test_dr_t01_strong_macro_and_strong_technical(sample_analysis: dict, config: dict) -> None:
    result = run_decision(sample_analysis, config)
    action = _action(result, "global_equities")
    assert result["decision_status"] == "READY_FOR_REVIEW"
    assert result["risk_assessment"]["status"] == "APPROVED"
    assert action["action"] == "PROPOSED_INCREASE"
    assert action["risk_status"] == "APPROVED"
    assert action["proposed_size_pct"] > 0
    assert result["asset_opportunities"][0]["attractiveness_score"] == 67.5
    assert "MACRO_TECHNICAL_CONFLICT" not in _codes(result)


def test_dr_t02_strong_macro_weak_technical_is_conditional(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["specialist_agents"]["macro"]["score"] = 80
    data["specialist_agents"]["technical"]["score"] = -60
    data["specialist_agents"]["technical"]["direction"] = "bearish"
    data["assets"][0]["components"] = {
        "macro_fundamentals": 80,
        "liquidity_conditions": 60,
        "bond_market_signals": 40,
        "equity_fundamentals": 70,
        "technical_signals": -40,
        "valuation_relative_attractiveness": 20,
    }
    result = run_decision(data, config)
    finding = _findings(result, "MACRO_TECHNICAL_CONFLICT")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR004"
    assert finding[0]["severity"] == "MAJOR"
    assert result["decision_status"] == "CONDITIONAL"
    assert result["risk_assessment"]["status"] == "APPROVED"
    assert result["confidence"]["decision_confidence"] < result["confidence"]["specialist_consensus"]
    action = _action(result, "global_equities")
    assert action["action"] == "PROPOSED_INCREASE"
    assert action["risk_status"] == "APPROVED"
    assert action["attractiveness_score"] == 41.5
    assert action["classification"] == "ATTRACTIVE"


def test_dr_t03_weak_macro_strong_technical_identifies_conflicting_horizons(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["specialist_agents"]["macro"].update(
        {"score": -70, "direction": "bearish", "horizon": "12 months"}
    )
    data["specialist_agents"]["technical"].update(
        {"score": 80, "direction": "bullish", "horizon": "2 weeks"}
    )
    result = run_decision(data, config)
    assert "MACRO_TECHNICAL_CONFLICT" in _codes(result)
    assert result["decision_status"] == "CONDITIONAL"
    assert result["disagreements"]
    macro_technical = next(
        item for item in result["disagreements"] if item["agents"] == ["macro", "technical"]
    )
    assert macro_technical["horizon_mismatch"] is True
    assert "Horizons differ" in macro_technical["explanation"]
    assert macro_technical["scores"] == {"macro": -70.0, "technical": 80.0}


def test_dr_t04_liquidity_contraction_with_bullish_equities(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["market_conditions"]["liquidity_direction"] = "contracting"
    data["specialist_agents"]["liquidity"].update(
        {"score": -70, "direction": "contracting"}
    )
    data["specialist_agents"]["equity"].update({"score": 70, "direction": "bullish"})
    result = run_decision(data, config)
    finding = _findings(result, "LIQUIDITY_EQUITY_CONTRADICTION")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR004"
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t05_rising_real_yields_with_bullish_gold(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["market_conditions"]["real_yields_direction"] = "rising"
    gold = next(asset for asset in data["assets"] if asset["asset"] == "gold")
    gold["components"] = {
        "macro_fundamentals": 50,
        "liquidity_conditions": 40,
        "bond_market_signals": 30,
        "equity_fundamentals": 20,
        "technical_signals": 60,
        "valuation_relative_attractiveness": 30,
    }
    result = run_decision(data, config)
    finding = _findings(result, "GOLD_REAL_YIELD_TENSION")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR004"
    gold_opportunity = next(
        item for item in result["asset_opportunities"] if item["asset"] == "gold"
    )
    assert gold_opportunity["attractiveness_score"] == 39.0
    assert gold_opportunity["classification"] == "ATTRACTIVE"
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t06_strong_usd_with_emerging_market_exposure(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["market_conditions"]["usd_direction"] = "strengthening"
    data["portfolio"]["positions"].append(
        {
            "symbol": "EEM",
            "asset_class": "equity",
            "sector": "em_equity",
            "currency": "BRL",
            "region": "emerging_markets",
            "weight": 0.04,
        }
    )
    result = run_decision(data, config)
    finding = _findings(result, "USD_EM_CURRENCY_RISK")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR004"
    assert "EEM" in finding[0]["evidence"]
    assert "BRL" in finding[0]["evidence"]
    assert result["portfolio_assessment"]["exposures_pct"]["emerging_markets"] == 4.0
    assert result["risk_assessment"]["status"] == "REQUIRES_REASSESSMENT"
    assert result["portfolio_assessment"]["portfolio_specific_approval"] is False
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t07_high_portfolio_concentration_reduces_or_rejects_increase(
    sample_analysis: dict, config: dict
) -> None:
    reduced = copy.deepcopy(sample_analysis)
    reduced["assets"][0]["asset"] = "SPY"
    reduced["portfolio"]["positions"][0]["weight"] = 0.145
    result = run_decision(reduced, config)
    action = _action(result, "SPY")
    assert action["risk_status"] == "APPROVED_WITH_REDUCED_EXPOSURE"
    assert action["proposed_size_pct"] == 0.5
    assert action["proposed_size_pct"] < action["risk_adjusted_size_pct"]
    assert "POSITION_SIZE_REDUCED" in _codes(result)
    assert result["risk_assessment"]["status"] == "APPROVED_WITH_REDUCED_EXPOSURE"
    assert result["decision_status"] == "CONDITIONAL"

    rejected = copy.deepcopy(reduced)
    rejected["portfolio"]["positions"][0]["weight"] = 0.15
    result = run_decision(rejected, config)
    action = _action(result, "SPY")
    assert action["risk_status"] == "REJECTED"
    assert action["proposed_size_pct"] == 0.0
    finding = _findings(result, "INSUFFICIENT_RISK_BUDGET")
    assert finding and finding[0]["rule_id"] == "DR008"
    assert result["risk_assessment"]["status"] == "REQUIRES_REASSESSMENT"
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t08_hard_drawdown_breach_triggers_risk_veto(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["portfolio"]["drawdown"] = 0.20
    result = run_decision(data, config)
    finding = _findings(result, "HARD_RISK_LIMIT_BREACH")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR003"
    assert finding[0]["severity"] == "CRITICAL"
    assert result["risk_assessment"]["status"] == "REJECTED"
    assert result["risk_assessment"]["hard_limit_breaches"]
    assert result["decision_status"] == "BLOCKED"
    action = _action(result, "global_equities")
    assert action["risk_status"] == "REJECTED"
    assert action["proposed_size_pct"] == 0.0
    assert "hard_risk_limit_breach" in action["applied_constraints"]


def test_dr_t09_missing_portfolio_data_blocks_portfolio_approval(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    del data["portfolio"]
    result = run_decision(data, config)
    finding = _findings(result, "MISSING_PORTFOLIO_HOLDINGS")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR012"
    assert finding[0]["severity"] == "CRITICAL"
    assert result["portfolio_assessment"]["portfolio_specific_approval"] is False
    assert result["risk_assessment"]["status"] == "INSUFFICIENT_DATA"
    assert result["decision_status"] == "BLOCKED"
    action = _action(result, "global_equities")
    assert action["risk_status"] == "INSUFFICIENT_DATA"
    assert action["proposed_size_pct"] == 0.0


def test_dr_t10_stale_market_data_is_conditional_or_blocked(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["data_quality"]["last_updated"] = "2026-12-15T00:00:00+08:00"
    result = run_decision(data, config)
    stale = _findings(result, "STALE_CRITICAL_DATA")
    assert len(stale) == 1
    assert stale[0]["rule_id"] == "DR002"
    assert stale[0]["severity"] == "MAJOR"
    assert "configured maximum 5 days" in stale[0]["evidence"]
    assert result["risk_assessment"]["status"] == "REQUIRES_REASSESSMENT"
    assert result["portfolio_assessment"]["portfolio_specific_approval"] is False
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t11_high_asset_correlation_requires_aggregate_assessment(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["portfolio"]["max_pairwise_correlation"] = 0.92
    result = run_decision(data, config)
    finding = _findings(result, "HIGH_HOLDING_CORRELATION")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR005"
    assert finding[0]["severity"] == "MAJOR"
    assert "aggregate exposure" in finding[0]["recommendation"].lower()
    assert result["risk_assessment"]["status"] == "REQUIRES_REASSESSMENT"
    assert result["decision_status"] == "CONDITIONAL"


def test_dr_t12_high_volatility_recalculates_position_sizing(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["assets"][0]["volatility"] = 0.40
    result = run_decision(data, config)
    finding = _findings(result, "HIGH_VOLATILITY_SIZING_REDUCED")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR006"
    assert finding[0]["severity"] == "INFO"
    action = _action(result, "global_equities")
    assert action["sizing_basis"]["volatility_scalar"] == 0.375
    assert action["risk_adjusted_size_pct"] == 4.6875
    assert action["risk_adjusted_size_pct"] < action["base_size_pct"]
    assert action["proposed_size_pct"] == 4.6875
    assert action["risk_status"] == "APPROVED"
    assert result["risk_assessment"]["status"] == "APPROVED"
    assert result["decision_status"] == "READY_FOR_REVIEW"


def test_dr_t13_all_assets_unattractive_recommends_hold_or_cash(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    for asset in data["assets"]:
        for component in asset["components"]:
            asset["components"][component] = -70
    result = run_decision(data, config)
    finding = _findings(result, "NO_ATTRACTIVE_OPPORTUNITY")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR010"
    assert finding[0]["severity"] == "INFO"
    assert all(
        opportunity["proposed_action"] == "AVOID"
        for opportunity in result["asset_opportunities"]
    )
    assert any(action["action"] == "HOLD_OR_CASH" for action in result["proposed_actions"])
    assert result["decision_status"] == "NO_ACTION"
    assert result["risk_assessment"]["status"] == "APPROVED"


def test_dr_t14_tava_failure_blocks_verified_recommendation(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["verification"] = {
        "tava_status": "FAIL",
        "verification_id": "VER-20261226-001",
    }
    result = run_decision(data, config)
    finding = _findings(result, "TAVA_VERIFICATION_FAILED")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR009"
    assert finding[0]["severity"] == "CRITICAL"
    assert result["decision_status"] == "BLOCKED"
    assert result["verification"]["tava_status"] == "FAIL"
    assert result["verification"]["verification_id"] == "VER-20261226-001"
    assert result["verification"]["verified"] is False
    assert result["risk_assessment"]["status"] == "APPROVED"


def test_dr_t15_conflicting_specialist_conclusions_are_explained(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["specialist_agents"]["macro"].update({"score": 70, "direction": "bullish"})
    data["specialist_agents"]["technical"].update({"score": -65, "direction": "bearish"})
    data["specialist_agents"]["bond"].update({"score": 55, "direction": "bullish"})
    data["specialist_agents"]["equity"].update({"score": -50, "direction": "bearish"})
    result = run_decision(data, config)
    assert len(result["disagreements"]) >= 3
    assert "MACRO_TECHNICAL_CONFLICT" in _codes(result)
    assert "SPECIALIST_DISAGREEMENT" in _codes(result)
    assert "LIQUIDITY_EQUITY_CONTRADICTION" in _codes(result)
    assert all(item["explanation"] for item in result["disagreements"])
    assert result["decision_status"] == "CONDITIONAL"
    assert result["confidence"]["decision_confidence"] < result["confidence"]["specialist_consensus"]


def test_dr001_missing_critical_data_blocks_verified_decision(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["data_quality"]["critical_missing_fields"] = ["usd_index"]
    result = run_decision(data, config)
    finding = _findings(result, "MISSING_CRITICAL_DATA")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR001"
    assert finding[0]["severity"] == "CRITICAL"
    assert "usd_index" in finding[0]["evidence"]
    assert result["risk_assessment"]["status"] == "INSUFFICIENT_DATA"
    assert result["decision_status"] == "BLOCKED"

    missing_agent = copy.deepcopy(sample_analysis)
    del missing_agent["specialist_agents"]["macro"]
    result = run_decision(missing_agent, config)
    assert "MISSING_CRITICAL_DATA" in _codes(result)
    assert result["risk_assessment"]["status"] == "INSUFFICIENT_DATA"
    assert result["decision_status"] == "BLOCKED"


def test_dr008_drawdown_soft_limit_stops_increases(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["portfolio"]["drawdown"] = 0.13
    result = run_decision(data, config)
    finding = _findings(result, "INSUFFICIENT_RISK_BUDGET")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR008"
    action = _action(result, "global_equities")
    assert action["risk_status"] == "REJECTED"
    assert action["proposed_size_pct"] == 0.0
    assert result["risk_assessment"]["status"] == "REQUIRES_REASSESSMENT"
    assert result["decision_status"] == "CONDITIONAL"


def test_dr007_unclear_regime_applies_conservative_sizing(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    data["market_regime"]["classification"] = "uncertain"
    data["market_regime"]["confidence"] = 0.50
    result = run_decision(data, config)
    finding = _findings(result, "UNCLEAR_MARKET_REGIME")
    assert len(finding) == 1
    assert finding[0]["rule_id"] == "DR007"
    assert result["market_regime"]["is_unclear"] is True
    assert result["market_regime"]["conservative_sizing_applied"] is True
    action = _action(result, "global_equities")
    assert action["sizing_basis"]["conservative_regime_factor"] == 0.5
    assert action["risk_adjusted_size_pct"] == pytest.approx(5.8594)
    assert action["risk_status"] == "APPROVED"


def test_dr010_no_attractive_opportunity_is_valid_without_holdings(
    sample_analysis: dict, config: dict
) -> None:
    data = copy.deepcopy(sample_analysis)
    for asset in data["assets"]:
        for component in asset["components"]:
            asset["components"][component] = -70
    result = run_decision(data, config)
    assert "NO_ATTRACTIVE_OPPORTUNITY" in _codes(result)
    hold = [action for action in result["proposed_actions"] if action["action"] == "HOLD_OR_CASH"]
    assert len(hold) == 1
    assert hold[0]["classification"] == "NOT_APPLICABLE"
    assert hold[0]["proposed_size_pct"] == 0.0
    assert result["decision_status"] == "NO_ACTION"
