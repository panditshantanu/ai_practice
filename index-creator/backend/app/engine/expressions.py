"""Sandboxed expression evaluator for the strategy DSL.

Used by `compute`, `filter`, `aggregate`, etc. We accept a small subset of
Python syntax (parsed with `ast.parse(..., mode='eval')`) and walk it under a
strict whitelist; anything outside the whitelist is rejected at parse time so
saved strategies are safe to re-run without code execution risk.

What's supported
----------------
- Literals: numbers, strings, booleans, `null` (treated as None).
- Column references: bare identifiers that exist on the DataFrame produce
  the corresponding pandas Series.
- Arithmetic: ``+ - * / // % **`` and unary ``-``.
- Comparisons: ``< <= > >= == !=`` (and the chained form ``a < b < c``).
- Logical: ``and`` / ``or`` / ``not``.
- Membership: ``x in [...]`` / ``x not in [...]``.
- Function calls: a fixed table of built-ins (``sum``, ``mean``, ``count_rows``,
  ``abs``, ``log``, ``exp``, ``sqrt``, ``pow``, ``min``, ``max``, ``round``,
  ``clip``, ``sign``, ``n_distinct``, ``percentile``, ``price_in``,
  ``convert``, ``if_then_else``).
- Strategy placeholders: ``$notional.amount``, ``$notional.currency``,
  ``$price_as_of``, ``$asset_class`` (preprocessed into safe identifiers).

What's NOT yet supported (deferred from §6.2 of requirements.md)
----------------------------------------------------------------
- SQL-style ``... over (partition by ...)`` window functions. Most can be
  emulated today as group-aggregation expressions inside a ``compute``;
  full window syntax will land alongside ``aggregate`` op work.
- Conditional expressions written as ``if a then b else c``. We support the
  same shape via ``if_then_else(cond, a, b)`` instead.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import pandas as pd

# --- Strategy placeholder preprocessing ---------------------------------------------------------

# Strategy placeholders use ``$`` syntax that isn't valid Python. We rewrite
# them to safe identifiers like ``__strategy_notional_amount__`` before parsing
# and bind those identifiers in the evaluation environment.

_PLACEHOLDER_RE = re.compile(r"\$([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)*)")


def _placeholder_var(path: str) -> str:
    return "__strategy_" + path.replace(".", "_") + "__"


def _rewrite_placeholders(source: str) -> tuple[str, list[str]]:
    """Replace ``$foo.bar`` with ``__strategy_foo_bar__`` and return the list of paths used."""
    placeholders: list[str] = []

    def _sub(match: re.Match[str]) -> str:
        placeholders.append(match.group(1))
        return _placeholder_var(match.group(1))

    return _PLACEHOLDER_RE.sub(_sub, source), placeholders


# --- Built-in function table ------------------------------------------------------------------


def _vector_or_scalar(values: Any) -> Any:
    if isinstance(values, pd.Series):
        return values
    if isinstance(values, (list, tuple, np.ndarray)):
        return pd.Series(list(values))
    return values


def _f_sum(values: Any) -> float:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return float(s.sum())
    return float(s) if s is not None else 0.0


def _f_mean(values: Any) -> float:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return float(s.mean())
    return float(s) if s is not None else 0.0


def _f_median(values: Any) -> float:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return float(s.median())
    return float(s) if s is not None else 0.0


def _f_std(values: Any) -> float:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return float(s.std(ddof=0))
    return 0.0


def _f_count_rows(env: "_Env") -> int:
    return int(len(env.df))


def _f_n_distinct(values: Any) -> int:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return int(s.nunique())
    return 1 if values is not None else 0


def _f_percentile(values: Any, p: float) -> float:
    s = _vector_or_scalar(values)
    if isinstance(s, pd.Series):
        return float(s.quantile(p))
    return float(s)


def _f_abs(x: Any) -> Any:
    if isinstance(x, pd.Series):
        return x.abs()
    return abs(x)


def _f_min(*args: Any) -> Any:
    if len(args) == 1 and isinstance(args[0], pd.Series):
        return float(args[0].min())
    if len(args) >= 2:
        return _binop_min(*args)
    return min(*args)


def _f_max(*args: Any) -> Any:
    if len(args) == 1 and isinstance(args[0], pd.Series):
        return float(args[0].max())
    if len(args) >= 2:
        return _binop_max(*args)
    return max(*args)


def _binop_min(*args: Any) -> Any:
    out = args[0]
    for v in args[1:]:
        if isinstance(out, pd.Series) or isinstance(v, pd.Series):
            out = pd.concat([_to_series(out), _to_series(v)], axis=1).min(axis=1)
        else:
            out = min(out, v)
    return out


def _binop_max(*args: Any) -> Any:
    out = args[0]
    for v in args[1:]:
        if isinstance(out, pd.Series) or isinstance(v, pd.Series):
            out = pd.concat([_to_series(out), _to_series(v)], axis=1).max(axis=1)
        else:
            out = max(out, v)
    return out


def _to_series(x: Any) -> pd.Series:
    if isinstance(x, pd.Series):
        return x
    return pd.Series([x])


def _f_round(x: Any, ndigits: int = 0) -> Any:
    if isinstance(x, pd.Series):
        return x.round(int(ndigits))
    return round(x, int(ndigits))


def _f_log(x: Any) -> Any:
    if isinstance(x, pd.Series):
        return np.log(x.astype(float))
    return math.log(float(x))


def _f_exp(x: Any) -> Any:
    if isinstance(x, pd.Series):
        return np.exp(x.astype(float))
    return math.exp(float(x))


def _f_sqrt(x: Any) -> Any:
    if isinstance(x, pd.Series):
        return np.sqrt(x.astype(float))
    return math.sqrt(float(x))


def _f_pow(x: Any, y: Any) -> Any:
    if isinstance(x, pd.Series) or isinstance(y, pd.Series):
        return np.power(_to_series(x).astype(float), _to_series(y).astype(float))
    return math.pow(float(x), float(y))


def _f_clip(x: Any, lo: float, hi: float) -> Any:
    if isinstance(x, pd.Series):
        return x.clip(lower=lo, upper=hi)
    return max(lo, min(hi, x))


def _f_sign(x: Any) -> Any:
    if isinstance(x, pd.Series):
        return np.sign(x)
    return (x > 0) - (x < 0)


def _f_if_then_else(cond: Any, a: Any, b: Any) -> Any:
    if isinstance(cond, pd.Series):
        return cond.where(cond, b).where(~cond.fillna(False), a) if False else _ite_series(cond, a, b)
    return a if cond else b


def _ite_series(cond: pd.Series, a: Any, b: Any) -> pd.Series:
    a_s = a if isinstance(a, pd.Series) else pd.Series([a] * len(cond), index=cond.index)
    b_s = b if isinstance(b, pd.Series) else pd.Series([b] * len(cond), index=cond.index)
    out = b_s.copy()
    out[cond.fillna(False).astype(bool)] = a_s[cond.fillna(False).astype(bool)]
    return out


def _f_price_in(env: "_Env", currency: str) -> pd.Series:
    """Return a per-row price expressed in `currency`.

    For now: only USD is fully supported. If the row's native price currency
    matches `currency`, return ``price``. Otherwise we fall back to the
    USD-equivalent implied by ``market_cap_usd / shares_outstanding``. Anything
    other than USD raises NotImplementedError until an FX adapter exists.
    """
    df = env.df
    currency = currency.upper()
    if currency != "USD":
        raise NotImplementedError(
            f"price_in({currency!r}): only USD is supported in MVP. "
            "An FX adapter is needed for non-USD conversions."
        )
    if "price_currency" in df.columns and "price" in df.columns:
        native_in_usd = df["price"]
        if "market_cap_usd" in df.columns and "shares_outstanding" in df.columns:
            implied_usd = df["market_cap_usd"] / df["shares_outstanding"].replace({0: np.nan})
            native_in_usd = pd.Series(
                np.where(df["price_currency"].str.upper() == "USD", df["price"], implied_usd),
                index=df.index,
            )
        return native_in_usd.astype(float)
    if "market_cap_usd" in df.columns and "shares_outstanding" in df.columns:
        return (df["market_cap_usd"] / df["shares_outstanding"]).astype(float)
    raise ValueError("price_in: DataFrame must carry price/market_cap data; did you run resolve_master?")


def _f_convert(amount: Any, from_ccy: str, to_ccy: str) -> Any:
    if from_ccy.upper() == to_ccy.upper():
        return amount
    raise NotImplementedError("convert(): only same-currency identity is supported in MVP.")


# --- AST-walking evaluator ----------------------------------------------------------------------


@dataclass
class _Env:
    df: pd.DataFrame
    placeholders: dict[str, Any]


_BINOPS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a ** b,
}

_CMPOPS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.In: lambda a, b: a.isin(b) if isinstance(a, pd.Series) else (a in b),
    ast.NotIn: lambda a, b: ~a.isin(b) if isinstance(a, pd.Series) else (a not in b),
}


class ExpressionError(ValueError):
    """Raised when an expression is invalid or contains a disallowed construct."""


_CONST_NAMES = {"true": True, "false": False, "null": None, "True": True, "False": False, "None": None}


def evaluate(
    expression: str,
    df: pd.DataFrame,
    placeholders: dict[str, Any] | None = None,
) -> Any:
    """Evaluate ``expression`` against ``df`` and ``placeholders``.

    Returns either a scalar (for purely aggregate expressions) or a pandas
    Series with the same index as ``df`` (for row-wise expressions).
    """
    rewritten, used = _rewrite_placeholders(expression)
    placeholders = placeholders or {}

    placeholder_env: dict[str, Any] = {}
    for path in used:
        if path in placeholders:
            placeholder_env[_placeholder_var(path)] = placeholders[path]
        else:
            raise ExpressionError(f"unknown strategy placeholder: ${path}")

    try:
        tree = ast.parse(rewritten, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"could not parse expression {expression!r}: {exc.msg}") from exc

    return _Eval(_Env(df=df, placeholders=placeholder_env)).visit(tree.body)


# --- Function lookup. Some functions need access to the environment. -----------------------------


def _build_function_table(env: _Env) -> dict[str, Callable[..., Any]]:
    return {
        "sum": _f_sum,
        "mean": _f_mean,
        "avg": _f_mean,
        "median": _f_median,
        "std": _f_std,
        "count_rows": lambda: _f_count_rows(env),
        "n_distinct": _f_n_distinct,
        "percentile": _f_percentile,
        "abs": _f_abs,
        "min": _f_min,
        "max": _f_max,
        "round": _f_round,
        "log": _f_log,
        "exp": _f_exp,
        "sqrt": _f_sqrt,
        "pow": _f_pow,
        "clip": _f_clip,
        "sign": _f_sign,
        "if_then_else": _f_if_then_else,
        "price_in": lambda ccy: _f_price_in(env, ccy),
        "convert": _f_convert,
    }


class _Eval(ast.NodeVisitor):
    def __init__(self, env: _Env) -> None:
        self.env = env
        self.functions = _build_function_table(env)

    def visit(self, node: ast.AST) -> Any:  # type: ignore[override]
        method = "visit_" + type(node).__name__
        fn = getattr(self, method, None)
        if fn is None:
            raise ExpressionError(f"unsupported syntax: {type(node).__name__}")
        return fn(node)

    # Literals / names ---------------------------------------------------------------------------

    def visit_Constant(self, node: ast.Constant) -> Any:
        return node.value

    def visit_Name(self, node: ast.Name) -> Any:
        name = node.id
        if name in _CONST_NAMES:
            return _CONST_NAMES[name]
        if name in self.env.placeholders:
            return self.env.placeholders[name]
        if name in self.env.df.columns:
            return self.env.df[name]
        raise ExpressionError(
            f"unknown reference {name!r}; not a column, placeholder, or constant"
        )

    def visit_List(self, node: ast.List) -> list[Any]:
        return [self.visit(e) for e in node.elts]

    def visit_Tuple(self, node: ast.Tuple) -> list[Any]:
        return [self.visit(e) for e in node.elts]

    # Operators ---------------------------------------------------------------------------------

    def visit_BinOp(self, node: ast.BinOp) -> Any:
        left = self.visit(node.left)
        right = self.visit(node.right)
        op_fn = _BINOPS.get(type(node.op))
        if op_fn is None:
            raise ExpressionError(f"unsupported binary operator: {type(node.op).__name__}")
        return op_fn(left, right)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> Any:
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.Not):
            if isinstance(operand, pd.Series):
                return ~operand.fillna(False).astype(bool)
            return not operand
        raise ExpressionError(f"unsupported unary operator: {type(node.op).__name__}")

    def visit_BoolOp(self, node: ast.BoolOp) -> Any:
        values = [self.visit(v) for v in node.values]
        if isinstance(node.op, ast.And):
            out = values[0]
            for v in values[1:]:
                out = (out & v) if (isinstance(out, pd.Series) or isinstance(v, pd.Series)) else (out and v)
            return out
        if isinstance(node.op, ast.Or):
            out = values[0]
            for v in values[1:]:
                out = (out | v) if (isinstance(out, pd.Series) or isinstance(v, pd.Series)) else (out or v)
            return out
        raise ExpressionError(f"unsupported bool op: {type(node.op).__name__}")

    def visit_Compare(self, node: ast.Compare) -> Any:
        left = self.visit(node.left)
        result: Any = None
        for op, comparator in zip(node.ops, node.comparators):
            right = self.visit(comparator)
            op_fn = _CMPOPS.get(type(op))
            if op_fn is None:
                raise ExpressionError(f"unsupported comparison: {type(op).__name__}")
            cmp = op_fn(left, right)
            result = cmp if result is None else (
                (result & cmp) if (isinstance(result, pd.Series) or isinstance(cmp, pd.Series)) else (result and cmp)
            )
            left = right
        return result

    # Calls --------------------------------------------------------------------------------------

    def visit_Call(self, node: ast.Call) -> Any:
        if not isinstance(node.func, ast.Name):
            raise ExpressionError("only direct function calls (foo(...)) are allowed")
        fname = node.func.id
        fn = self.functions.get(fname)
        if fn is None:
            raise ExpressionError(f"unknown function {fname!r}")
        if node.keywords:
            raise ExpressionError(f"function {fname!r} does not accept keyword arguments")
        args = [self.visit(a) for a in node.args]
        return fn(*args)
