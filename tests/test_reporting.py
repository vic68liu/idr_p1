from __future__ import annotations

import json
from pathlib import Path

import pytest

from idr.cli import main
from idr.engine import run_decision
from idr.errors import ConfigError, InputError
from idr.loader import load_config
from idr.reporting import write_reports


def test_write_reports_creates_json_and_markdown(
    sample_analysis: dict, config: dict, tmp_path: Path
) -> None:
    result = run_decision(sample_analysis, config)
    paths = write_reports(result, tmp_path)
    assert paths["json"].is_file()
    assert paths["markdown"].is_file()
    payload = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert payload == result
    markdown = paths["markdown"].read_text(encoding="utf-8")
    for heading in (
        "# Investment Decision & Risk Management Report",
        "## Executive Summary",
        "## Market Regime",
        "## Asset Attractiveness",
        "## Portfolio Assessment",
        "## Proposed Actions",
        "## Risk Analysis",
        "## Scenarios (P1 Provisional)",
        "## Invalidation Conditions",
        "## TAVA Verification",
        "## Human Approval Requirements",
    ):
        assert heading in markdown
    assert "no action has been executed" in markdown
    assert "not an execution instruction" in markdown


def test_cli_decide_writes_reports(sample_path: Path, tmp_path: Path) -> None:
    exit_code = main(
        [
            "decide",
            str(sample_path),
            "--output-dir",
            str(tmp_path),
            "--quiet",
        ]
    )
    assert exit_code == 0
    assert (tmp_path / "decision_result.json").is_file()
    assert (tmp_path / "decision_report.md").is_file()


def test_cli_gate_exit_code_on_blocked(
    sample_analysis: dict, config: dict, tmp_path: Path
) -> None:
    blocked = dict(sample_analysis)
    blocked["verification"] = {"tava_status": "FAIL", "verification_id": "VER-1"}
    input_path = tmp_path / "blocked.json"
    input_path.write_text(json.dumps(blocked), encoding="utf-8")
    exit_code = main(
        [
            "decide",
            str(input_path),
            "--output-dir",
            str(tmp_path),
            "--quiet",
            "--gate-exit-code",
        ]
    )
    assert exit_code == 1
    result = json.loads((tmp_path / "decision_result.json").read_text(encoding="utf-8"))
    assert result["decision_status"] == "BLOCKED"


def test_missing_config_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_missing_timestamp_raises_input_error(sample_analysis: dict, config: dict) -> None:
    data = dict(sample_analysis)
    data.pop("timestamp", None)
    data.pop("decision_context", None)
    data["analysis_timestamp"] = None
    with pytest.raises(InputError):
        run_decision(data, config)
