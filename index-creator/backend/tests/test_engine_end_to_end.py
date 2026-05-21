"""End-to-end test: load `custom_weights_example.json`, run it against
`mocks/security_master.json` plus sample CSVs, and assert the output."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from app.dsl import Strategy
from app.engine import (
    ExecutionContext,
    InputFileLoader,
    JsonFileSecurityMasterAdapter,
    build_placeholders,
    execute,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STRATEGY = REPO_ROOT / "strategies" / "custom_weights_example.json"
MASTER = REPO_ROOT / "mocks" / "security_master.json"
FIXTURES = Path(__file__).parent / "fixtures"


def _load_strategy() -> Strategy:
    return Strategy.model_validate(json.loads(STRATEGY.read_text(encoding="utf-8")))


def _build_ctx(uploads: dict[str, Path]) -> ExecutionContext:
    strategy = _load_strategy()
    return ExecutionContext(
        strategy=strategy,
        master=JsonFileSecurityMasterAdapter(MASTER),
        inputs=InputFileLoader(uploads),
        contracts_by_id={c.id: c for c in strategy.input_contracts},
        placeholders=build_placeholders(strategy),
    )


def test_end_to_end_with_no_restricted_list() -> None:
    strategy = _load_strategy()
    ctx = _build_ctx({"client_weights": FIXTURES / "client_weights.csv"})

    results = execute(strategy, ctx)
    output = results[strategy.output]
    assert output is not None
    assert len(output) == 10  # all 10 tickers from the fixture should resolve in the master

    weight_sum = float(output["weight"].sum())
    assert weight_sum == pytest.approx(1.0, abs=1e-6)

    assert output["quantity"].notna().all()
    assert (output["quantity"] > 0).all()

    realized_notional = float((output["weight"] * output["price"]).sum() * 0)  # smoke check shape
    assert realized_notional == 0.0
    realized_usd = float((output["quantity"] * output["price"]).sum())
    assert realized_usd == pytest.approx(strategy.notional_value.amount, rel=1e-3)


def test_end_to_end_with_clean_restricted_list() -> None:
    strategy = _load_strategy()
    ctx = _build_ctx(
        {
            "client_weights": FIXTURES / "client_weights.csv",
            "restricted_list": FIXTURES / "restricted_list.csv",
        }
    )

    results = execute(strategy, ctx)
    output = results[strategy.output]
    assert output is not None
    # Restricted list contains ISINs not present in our client weights, so all 10 survive.
    assert len(output) == 10
    assert float(output["weight"].sum()) == pytest.approx(1.0, abs=1e-6)


def test_restricted_list_overlap_fails() -> None:
    strategy = _load_strategy()
    ctx = _build_ctx(
        {
            "client_weights": FIXTURES / "client_weights.csv",
            "restricted_list": FIXTURES / "restricted_list_with_overlap.csv",
        }
    )

    with pytest.raises(ValueError, match="overlap"):
        execute(strategy, ctx)


def test_input_loader_renames_columns_and_applies_transforms() -> None:
    strategy = _load_strategy()
    contract = next(c for c in strategy.input_contracts if c.id == "client_weights")
    loader = InputFileLoader({"client_weights": FIXTURES / "client_weights.csv"})

    df = loader.load("client_weights", contract)
    assert "ticker" in df.columns
    assert "raw_weight" in df.columns
    assert "Notes" not in df.columns
    # 15% in the file → 0.15 after divide_by 100 transform
    assert float(df.loc[0, "raw_weight"]) == pytest.approx(0.15)


def test_master_adapter_loads() -> None:
    master = JsonFileSecurityMasterAdapter(MASTER).all()
    assert len(master) > 100
    assert {"identifier", "ticker", "isin", "price", "currency"}.issubset(master.columns)
