from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from . import AGENT_VERSION, __version__
from .engine import run_decision
from .errors import IdrError
from .loader import load_config, load_input
from .reporting import write_reports


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="idr",
        description="Investment Decision & Risk Management Agent (IDR) — deterministic decision and risk engine (P1)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"idr {__version__} (IDR agent v{AGENT_VERSION}, phase P1)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    decide = subparsers.add_parser("decide", help="Produce a risk-controlled investment decision")
    decide.add_argument("input", type=Path, help="Path to the decision input JSON")
    decide.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports"),
        help="Directory for decision_result.json and decision_report.md",
    )
    decide.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Directory containing decision, scoring, risk, and portfolio config files",
    )
    decide.add_argument(
        "--decision-timestamp",
        default=None,
        help="ISO-8601 reference time when not provided by the input",
    )
    decide.add_argument(
        "--gate-exit-code",
        action="store_true",
        help="Exit with code 1 when the decision status is BLOCKED",
    )
    decide.add_argument("--quiet", action="store_true", help="Suppress the summary line")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "decide":
        parser.print_help()
        return 2

    try:
        config = load_config(args.config_dir)
        data = load_input(args.input)
        result = run_decision(
            data,
            config,
            decision_timestamp=args.decision_timestamp,
        )
        paths = write_reports(result, args.output_dir)
    except IdrError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not args.quiet:
        print(
            f"{result['decision_status']} risk_gate={result['risk_assessment']['status']} "
            f"findings={len(result['findings'])} "
            f"result={paths['json']} report={paths['markdown']}"
        )

    if args.gate_exit_code and result["decision_status"] == "BLOCKED":
        return 1
    return 0
