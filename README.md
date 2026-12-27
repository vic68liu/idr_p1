# IDR P1 — Investment Decision & Risk Management Agent

Deterministic Python decision and risk engine (Phase P1) implementing the IDR v1.0 specification.

IDR converts upstream specialist intelligence into an evidence-based, risk-controlled investment recommendation. The **Decision Engine** proposes what to do; the **Risk Management Engine** determines what is allowed. The risk gate has veto authority, hard risk limits cannot be overridden by high attractiveness scores, and every output is recommendation-only with human approval required.

## P1 scope

| Capability | P1 status |
| --- | --- |
| Input schema and data-quality validation | Implemented |
| Freshness checks for critical data and specialist outputs | Implemented |
| Specialist signal reconciliation and disagreement reporting | Implemented |
| Asset attractiveness scoring (six configured components) | Implemented |
| Risk gate with veto authority (`DR001`–`DR012`) | Implemented |
| Portfolio exposure, drawdown, correlation, and currency checks | Implemented |
| Risk-budget and volatility-adjusted position sizing | Implemented |
| Decision JSON + Markdown reporting | Implemented |
| Market regime detection (consumes upstream regime with rules) | P1 partial |
| Multi-agent intelligence integration | P2 |
| Full scenario generation and contradiction analysis | P2 |
| VaR / CVaR and stress testing | P3 |
| Historical outcome evaluation, learning, controlled evolution | P4 |

Provisional P1 elements (`scenario_generation`, `invalidation_conditions`, stress-testing status) are explicitly marked in the output metadata and report.

## Quick start

```bash
cd idr_p1
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m idr decide examples/sample_decision_input.json --output-dir reports
pytest -q
```

Generated files:

```plaintext
reports/
├── decision_result.json
└── decision_report.md
```

## CLI

```text
python -m idr decide INPUT --output-dir reports [--config-dir config] [--decision-timestamp ISO8601] [--gate-exit-code]
python -m idr --version
```

- `--gate-exit-code`: exit with code 1 when decision status is `BLOCKED` (default exit code is 0 for any completed decision).
- Exit code 2 indicates invalid input, config, or arguments.
- Output is deterministic: the decision timestamp is taken from `decision_context.decision_timestamp`, then `decision_timestamp`, then `timestamp`, then `analysis_timestamp`, then `--decision-timestamp`. No wall-clock time is used.

## Input package

See `schemas/decision-input.schema.json`, `schemas/portfolio.schema.json`, and `examples/sample_decision_input.json`. Key sections:

- `market_regime`: upstream classification and confidence.
- `market_conditions` (optional): real-yields direction, USD direction, liquidity direction used for cross-signal tension checks.
- `specialist_agents`: macro, liquidity, bond, equity, technical, and risk outputs with direction, score, confidence, horizon, evidence, data quality, and `as_of`.
- `assets`: per-asset asset class, the six component scores in `[-100, 100]`, and optional volatility, stop-loss distance, sector, region, currency.
- `portfolio`: positions, optional `total_value`, `drawdown` (fraction), `max_pairwise_correlation`, and optional stress-test results.
- `constraints`: optional portfolio constraints that can only tighten configured limits.
- `data_quality`: `status`, `critical_missing_fields`, `last_updated`.
- `verification`: optional TAVA status (`PASS`, `CONDITIONAL`, `FAIL`, `PENDING`).

Portfolio position weights are fractions of total portfolio value (for example `0.14` = 14%). If `weight` is absent, `market_value / total_value` is used; missing portfolio data is never treated as zero.

## Scoring model

Asset attractiveness is a configurable weighted sum of six normalized component scores:

| Component | Default weight |
| --- | --- |
| Macro fundamentals | 20% |
| Liquidity conditions | 20% |
| Bond market signals | 15% |
| Equity fundamentals | 15% |
| Technical signals | 15% |
| Valuation and relative attractiveness | 15% |

Classification bands are configurable in `config/scoring-weights.yaml`:

| Attractiveness | Classification |
| --- | --- |
| +60 to +100 | `STRONGLY_ATTRACTIVE` |
| +30 to +59 | `ATTRACTIVE` |
| between -30 and +30 | `NEUTRAL` |
| -59 to -30 | `UNATTRACTIVE` |
| -100 to -60 | `STRONGLY_UNATTRACTIVE` |

These weights and bands are initial configuration values, not empirically validated investment parameters.

## Position sizing

Only `ATTRACTIVE` and `STRONGLY_ATTRACTIVE` assets receive proposed increases. Sizing is deterministic:

```text
base_size_pct = risk_budget_per_position_pct / stop_loss_pct * 100
risk_adjusted_size_pct = base_size_pct * attractiveness_factor * volatility_scalar * conservative_regime_factor
proposed_size_pct = min(risk_adjusted_size_pct, available exposure capacities)
```

- `volatility_scalar = min(1, target_volatility / asset_volatility)`; high volatility (`DR006`) is reported and sizing is recalculated.
- Unclear market regime (`DR007`) applies `conservative_sizing_multiplier`.
- Available capacities cover single-asset, equity, sector, and currency limits versus existing exposures.
- Capacity reductions produce `APPROVED_WITH_REDUCED_EXPOSURE`; exhausted capacity or soft drawdown limits reject increases (`DR008`).
- Hard risk-limit breaches, missing portfolio data, or TAVA failure reject/block proposed increases (`DR003`, `DR012`, `DR009`).
- P1 checks each proposal's capacity against existing exposures (not cumulative across multiple simultaneous proposals).

## Risk gate and decision status

Risk gate outputs: `APPROVED`, `APPROVED_WITH_REDUCED_EXPOSURE`, `REQUIRES_REASSESSMENT`, `REJECTED`, `INSUFFICIENT_DATA`.

Decision status outputs: `READY_FOR_REVIEW`, `CONDITIONAL`, `BLOCKED`, `NO_ACTION`.

The final output never implies that a proposed action has been executed. `human_approval_required` remains true by default, and `verification.verified` is false unless TAVA has returned `PASS` and the decision is not blocked.

## Implemented decision and risk rules

| Rule | Implementation |
| --- | --- |
| DR001 | Missing critical data blocks verified decision (`INSUFFICIENT_DATA`, `BLOCKED`). |
| DR002 | Stale critical data is reported as `STALE_CRITICAL_DATA`; conditional or rejected per config. |
| DR003 | Hard risk-limit breach rejects proposed increases and triggers risk veto. |
| DR004 | Macro/technical, liquidity/equity, gold/real-yield, and USD/EM tensions are reported for investigation with reduced confidence. |
| DR005 | High holding correlation requires aggregate exposure assessment. |
| DR006 | High volatility recalculates position sizing. |
| DR007 | Unclear regime applies conservative sizing to the conservative scenario. |
| DR008 | Insufficient risk budget prevents exposure increases. |
| DR009 | TAVA critical failure blocks the verified recommendation; CONDITIONAL forces conditional review. |
| DR010 | No attractive opportunity yields a hold/cash decision. |
| DR011 | Specialist disagreement is reported explicitly with scores, directions, and horizons. |
| DR012 | Missing portfolio holdings prevent portfolio-specific risk approval. |

## Configuration

All rules are versioned YAML files in `config/`:

- `decision-rules.yaml`: required fields, data quality freshness, regime rules, conflict thresholds, TAVA gating.
- `scoring-weights.yaml`: component weights, attractiveness bands, position-size factors.
- `risk-rules.yaml`: risk gate settings, drawdown soft ratio, sizing parameters, EM currency list.
- `portfolio-config.yaml`: portfolio profile, hard risk controls, decision permissions, verification requirements.

## Output

`decision_result.json` conforms to `schemas/decision-output.schema.json` and embeds `schemas/risk-assessment.schema.json`. Every finding includes `finding_id`, `rule_id`, category, severity, code, evidence, impact, recommendation, and human-approval flag. `decision_report.md` contains the human-readable report with executive summary, regime, confidence, asset attractiveness, portfolio assessment, proposed actions, sizing, risk analysis, provisional scenarios, invalidation conditions, disagreements, TAVA status, findings, recommendations, and approval requirements.

## Programmatic use

```python
import json
from pathlib import Path
from idr.engine import run_decision
from idr.loader import load_config

data = json.loads(Path("examples/sample_decision_input.json").read_text(encoding="utf-8"))
config = load_config(Path("config"))
result = run_decision(data, config)
print(result["decision_status"], result["risk_assessment"]["status"])
```

## Guardrails

- Never treat missing data as zero; missing values are reported as findings.
- Never modify the original input package.
- Never execute trades or imply execution.
- Never let attractiveness override a hard risk constraint.
- Every finding is backed by evidence and traceable to a rule ID and config version.
- Output is deterministic for identical inputs, rules, and versions.
