"""Unit tests for the expression evaluator."""
from __future__ import annotations

import pandas as pd
import pytest

from app.engine.expressions import ExpressionError, evaluate


@pytest.fixture
def df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "weight": [1.0, 2.0, 3.0, 4.0],
            "sector": ["Tech", "Tech", "Energy", "Energy"],
            "price": [10.0, 20.0, 30.0, 40.0],
        }
    )


def test_arithmetic_and_normalization(df: pd.DataFrame) -> None:
    out = evaluate("weight / sum(weight)", df)
    assert isinstance(out, pd.Series)
    assert pytest.approx(out.tolist()) == [0.1, 0.2, 0.3, 0.4]


def test_count_rows_and_constant(df: pd.DataFrame) -> None:
    out = evaluate("1.0 / count_rows()", df)
    assert out == pytest.approx(0.25)


def test_filter_predicate(df: pd.DataFrame) -> None:
    out = evaluate("price > 15", df)
    assert isinstance(out, pd.Series)
    assert out.tolist() == [False, True, True, True]


def test_membership_in_list(df: pd.DataFrame) -> None:
    out = evaluate('sector in ["Tech"]', df)
    assert out.tolist() == [True, True, False, False]


def test_strategy_placeholders(df: pd.DataFrame) -> None:
    out = evaluate(
        "weight * $notional.amount",
        df,
        placeholders={"notional.amount": 1000.0, "notional.currency": "USD"},
    )
    assert out.tolist() == [1000.0, 2000.0, 3000.0, 4000.0]


def test_unknown_column_rejected(df: pd.DataFrame) -> None:
    with pytest.raises(ExpressionError):
        evaluate("nope * 2", df)


def test_disallowed_syntax_rejected(df: pd.DataFrame) -> None:
    with pytest.raises(ExpressionError):
        evaluate("__import__('os')", df)
    with pytest.raises(ExpressionError):
        evaluate("[x for x in [1,2]]", df)


def test_unknown_placeholder_rejected(df: pd.DataFrame) -> None:
    with pytest.raises(ExpressionError):
        evaluate("$something.weird", df, placeholders={})


def test_if_then_else(df: pd.DataFrame) -> None:
    out = evaluate("if_then_else(price > 20, 1.0, 0.0)", df)
    assert out.tolist() == [0.0, 0.0, 1.0, 1.0]
