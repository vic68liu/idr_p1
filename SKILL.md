---
name: idr-decision-risk
description: Produce a deterministic, risk-controlled investment decision from macro, liquidity, bond, equity, technical, and risk agent outputs, including asset attractiveness, position sizing, risk gate, and decision reports.
version: "1.0"
---

# IDR — Investment Decision & Risk Management Agent (Skill)

## When to use

Use this skill when asked to turn cross-asset intelligence into an investment recommendation, to score asset attractiveness, to check portfolio exposure and risk limits, to size a proposed position, to enforce a risk veto, or to produce a recommendation-only decision package with risk gate and TAVA verification status.

## Command

```bash
python -m idr decide <decision_input.json> --output-dir reports
```

Optional flags:

- `--config-dir <dir>`: configuration directory (default `config`).
- `--decision-timestamp <ISO8601>`: reference time when the input does not provide one.
- `--gate-exit-code`: return exit code 1 when the decision status is `BLOCKED`.

## Inputs

A JSON decision input matching `schemas/decision-input.schema.json`. Sample: `examples/sample_decision_input.json`. Portfolio holdings must match `schemas/portfolio.schema.json`.

## Outputs

- `decision_result.json` — machine-readable result matching `schemas/decision-output.schema.json`.
- `decision_report.md` — human-readable decision report.

## Behaviour

1. Never modify the input decision package.
2. Never fabricate missing inputs; report them as findings.
3. Never treat missing data as zero.
4. Never let attractiveness scores override hard risk limits.
5. Present cash or holding as a legitimate decision.
6. Cite evidence for every finding and trace it to a rule ID and config version.
7. Mark scenario generation and stress testing as provisional / P3 where applicable.
8. Never imply execution; output is recommendation-only and requires human approval.

## Interpretation

Decision status:

- `READY_FOR_REVIEW`: deterministic checks pass; recommendation awaits TAVA and human review.
- `CONDITIONAL`: conflicts, stale data, reduced exposure, or reassessment required.
- `BLOCKED`: hard risk veto, insufficient data, missing portfolio, or TAVA FAIL.
- `NO_ACTION`: no asset meets the attractiveness threshold; hold or cash is appropriate.

Risk gate:

- `APPROVED`: proposed increases pass all checks.
- `APPROVED_WITH_REDUCED_EXPOSURE`: proposed increases are capped by exposure limits.
- `REQUIRES_REASSESSMENT`: stale data, correlation, currency, or risk-budget issues.
- `REJECTED`: hard risk-limit breach or risk veto.
- `INSUFFICIENT_DATA`: critical inputs or portfolio holdings are missing.
