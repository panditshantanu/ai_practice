"""Smoke tests: DSL pydantic models accept the canonical example strategy."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.dsl import Strategy

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "strategies" / "custom_weights_example.json"


def test_custom_weights_example_parses() -> None:
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    strategy = Strategy.model_validate(raw)
    assert strategy.output == "index"
    assert "index" in strategy.nodes
    assert any(c.id == "client_weights" for c in strategy.input_contracts)


def test_op_args_are_validated() -> None:
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    strategy = Strategy.model_validate(raw)
    for ops in strategy.nodes.values():
        for op in ops:
            op.validated_args()


def test_output_must_reference_known_node() -> None:
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    raw["output"] = "does_not_exist"
    with pytest.raises(Exception):
        Strategy.model_validate(raw)
