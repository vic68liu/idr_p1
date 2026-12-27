from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from idr.loader import load_config  # noqa: E402


@pytest.fixture(scope="session")
def config() -> dict:
    return load_config(ROOT / "config")


@pytest.fixture(scope="session")
def sample_path() -> Path:
    return ROOT / "examples" / "sample_decision_input.json"


@pytest.fixture
def sample_analysis(sample_path: Path) -> dict:
    return copy.deepcopy(json.loads(sample_path.read_text(encoding="utf-8")))
