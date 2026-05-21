"""Strategy executor: builds the DAG, runs each node's op pipeline, returns
the named DataFrames.

Op handlers are pure functions of ``(args, current_df, ctx) -> DataFrame``.
The dispatch table at the bottom of this file is the only place that needs
to grow when a new primitive is added.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

import pandas as pd

from app.dsl import InputContract, Op, Strategy
from app.dsl.ops import (
    ComputeArgs,
    ConcatArgs,
    DifferenceArgs,
    FilterArgs,
    NormalizeArgs,
    RenameArgs,
    ResolveMasterArgs,
    SelectArgs,
    SortArgs,
    SourceIndexArgs,
    SourceInputArgs,
    SourceMasterArgs,
    SourceRefArgs,
    TopBottomNArgs,
    UnionArgs,
)

from app.engine.adapters import InputFileLoader, SecurityMasterAdapter
from app.engine.expressions import evaluate

# ----------------------------------------------------------------------------------------------------
# Execution context
# ----------------------------------------------------------------------------------------------------


@dataclass
class ExecutionContext:
    strategy: Strategy
    master: SecurityMasterAdapter
    inputs: InputFileLoader
    contracts_by_id: dict[str, InputContract]
    placeholders: dict[str, Any]
    node_results: dict[str, pd.DataFrame | None] = field(default_factory=dict)


def build_placeholders(strategy: Strategy) -> dict[str, Any]:
    return {
        "notional.amount": strategy.notional_value.amount,
        "notional.currency": strategy.notional_value.currency,
        "price_as_of": strategy.price_as_of,
        "asset_class": strategy.asset_class,
    }


# ----------------------------------------------------------------------------------------------------
# DAG ordering
# ----------------------------------------------------------------------------------------------------


def _collect_refs(op: Op) -> list[str]:
    """Pull out node names this op depends on."""
    refs: list[str] = []
    args = op.args or {}

    if op.op == "source.ref" and "name" in args:
        refs.append(args["name"])

    for fld in ("subtract", "sources", "others", "right"):
        v = args.get(fld)
        if v is None:
            continue
        items = v if isinstance(v, list) else [v]
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("ref"), str):
                refs.append(item["ref"])
    return refs


def _topological_order(strategy: Strategy) -> list[str]:
    nodes = list(strategy.nodes.keys())
    indeg: dict[str, int] = {n: 0 for n in nodes}
    edges: dict[str, set[str]] = {n: set() for n in nodes}
    for name, ops in strategy.nodes.items():
        deps: set[str] = set()
        for op in ops:
            for r in _collect_refs(op):
                if r in nodes and r != name:
                    deps.add(r)
        for d in deps:
            edges[d].add(name)
        indeg[name] = len(deps)

    queue = deque([n for n, d in indeg.items() if d == 0])
    order: list[str] = []
    while queue:
        n = queue.popleft()
        order.append(n)
        for m in edges[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)

    if len(order) != len(nodes):
        cyc = [n for n, d in indeg.items() if d > 0]
        raise ValueError(f"cycle detected in strategy nodes: {cyc}")
    return order


# ----------------------------------------------------------------------------------------------------
# Op handlers
# ----------------------------------------------------------------------------------------------------


def _resolve_secondary(ctx: ExecutionContext, item: dict[str, Any]) -> pd.DataFrame | None:
    """Materialize a `{ref}` or `{pipeline}` reference from a multi-DF op's args."""
    if "ref" in item and item["ref"]:
        return ctx.node_results.get(item["ref"])
    if "pipeline" in item and item["pipeline"]:
        ops = [Op.model_validate(o) for o in item["pipeline"]]
        return _execute_pipeline(ops, ctx)
    raise ValueError(f"secondary DataFrame reference must include `ref` or `pipeline`: {item!r}")


def op_source_master(_args: SourceMasterArgs, _df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    return ctx.master.all()


def op_source_index(args: SourceIndexArgs, _df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    raise NotImplementedError(f"source.index not implemented in MVP (requested {args.name!r}).")


def op_source_input(args: SourceInputArgs, _df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    contract = ctx.contracts_by_id.get(args.input_id)
    if contract is None:
        raise ValueError(f"source.input: no input_contract declared with id {args.input_id!r}")
    if not ctx.inputs.has(args.input_id):
        raise FileNotFoundError(
            f"source.input: input {args.input_id!r} required but not uploaded for this run"
        )
    return ctx.inputs.load(args.input_id, contract)


def op_source_ref(args: SourceRefArgs, _df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    other = ctx.node_results.get(args.name)
    if other is None:
        raise ValueError(f"source.ref: node {args.name!r} has no result (skipped or undefined)")
    return other.copy()


def op_resolve_master(args: ResolveMasterArgs, df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("resolve_master: no current DataFrame to resolve")
    if args.on not in df.columns:
        raise ValueError(
            f"resolve_master(on={args.on!r}): column {args.on!r} not present in DataFrame "
            f"(have: {list(df.columns)})"
        )
    master = ctx.master.all()
    if args.on not in master.columns:
        raise ValueError(f"resolve_master(on={args.on!r}): master has no such column")
    df = df.copy()
    df[args.on] = df[args.on].astype("string").str.strip()
    master_subset = master[master[args.on].notna()]
    join_cols = [c for c in master_subset.columns if c == args.on or c not in df.columns]
    return df.merge(master_subset[join_cols], on=args.on, how="left", validate="m:1")


def op_select(args: SelectArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("select: no current DataFrame")
    missing = [c for c in args.columns if c not in df.columns]
    if missing:
        raise ValueError(f"select: unknown column(s) {missing}")
    return df[args.columns].copy()


def op_filter(args: FilterArgs, df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("filter: no current DataFrame")
    mask = evaluate(args.where, df, ctx.placeholders)
    if not isinstance(mask, pd.Series):
        raise ValueError(f"filter: predicate must produce a boolean Series, got {type(mask).__name__}")
    mask = mask.fillna(False).astype(bool)
    return df[mask].copy()


def op_compute(args: ComputeArgs, df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("compute: no current DataFrame")
    value = evaluate(args.expression, df, ctx.placeholders)
    out = df.copy()
    if isinstance(value, pd.Series):
        out[args.column] = value.values
    else:
        out[args.column] = value
    return out


def op_sort(args: SortArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("sort: no current DataFrame")
    return df.sort_values(by=args.by, ascending=not args.descending).reset_index(drop=True)


def op_top_n(args: TopBottomNArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("top_n: no current DataFrame")
    method = "first" if args.ties == "keep_first" else "all"
    sorted_df = df.sort_values(by=args.by, ascending=False)
    return sorted_df.head(args.n if method == "first" else max(args.n, 0)).reset_index(drop=True)


def op_bottom_n(args: TopBottomNArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("bottom_n: no current DataFrame")
    sorted_df = df.sort_values(by=args.by, ascending=True)
    return sorted_df.head(args.n).reset_index(drop=True)


def op_normalize(args: NormalizeArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("normalize: no current DataFrame")
    out = df.copy()
    if args.partition_by:
        out[args.column] = out[args.column] / out.groupby(args.partition_by)[args.column].transform("sum")
    else:
        total = out[args.column].sum()
        if total == 0:
            raise ValueError(f"normalize: column {args.column!r} sums to zero; cannot normalize")
        out[args.column] = out[args.column] / total
    return out


def op_rename(args: RenameArgs, df: pd.DataFrame | None, _ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("rename: no current DataFrame")
    return df.rename(columns=args.mapping).copy()


def op_difference(args: DifferenceArgs, df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    if df is None:
        raise ValueError("difference: no current DataFrame")
    if args.on not in df.columns:
        raise ValueError(f"difference(on={args.on!r}): column not in DataFrame")

    forbidden: set[Any] = set()
    for spec in args.subtract:
        other = _resolve_secondary(ctx, spec)
        if other is None or args.on not in other.columns:
            continue
        forbidden.update(other[args.on].dropna().tolist())

    if not forbidden:
        return df.copy()

    overlap = df[df[args.on].isin(forbidden)]
    if not overlap.empty:
        if args.on_violation == "fail":
            raise ValueError(
                f"difference: {len(overlap)} row(s) in current node overlap the subtraction set "
                f"on {args.on!r}; on_violation=fail. Sample: "
                f"{overlap[args.on].head(5).tolist()}"
            )
        if args.on_violation == "warn":
            # TODO: surface warnings to the caller; for now this is a no-op.
            pass
    return df[~df[args.on].isin(forbidden)].copy()


def op_union(args: UnionArgs, df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    pieces = [df] if df is not None else []
    for spec in args.others:
        other = _resolve_secondary(ctx, spec)
        if other is not None:
            pieces.append(other)
    if not pieces:
        return pd.DataFrame()
    out = pd.concat(pieces, axis=0, ignore_index=True, sort=False)
    on_cols = args.on
    if on_cols:
        missing = [c for c in on_cols if c not in out.columns]
        if missing:
            raise ValueError(
                f"union: result is missing key column(s) {missing!r}. "
                f"After resolve_master, each input should carry the same key (typically "
                f"`identifier` from the security master). Have columns: {list(out.columns)}. "
                f"Reconcile identifier types in separate nodes first, then union on `identifier`."
            )
        out = out.drop_duplicates(subset=on_cols, keep="first")
    return out.reset_index(drop=True)


def op_concat(args: ConcatArgs, _df: pd.DataFrame | None, ctx: ExecutionContext) -> pd.DataFrame:
    """Blend several named nodes on a single canonical key (default `identifier` from master)
    and a shared weight column, scaling each source by ``weight_scale`` then summing weights.

    **Master-first pattern:** each ``ref`` node should: ``source.input`` → normalize weights
    if needed → ``resolve_master`` on the file's id column (``isin`` / ``sedol`` / …) so the
    master adds ``identifier`` → ``compute`` final sleeve weight. Then ``concat`` merges.
    """
    on_col = args.on
    wcol = args.weight_column
    if args.combine != "weighted_sum" or args.on_overlap != "sum":
        raise NotImplementedError("concat: only combine=weighted_sum with on_overlap=sum in MVP")
    pieces: list[pd.DataFrame] = []
    for i, src in enumerate(args.sources):
        if not src.ref:
            continue
        d = ctx.node_results.get(src.ref)
        if d is None or d.empty:
            continue
        if on_col not in d.columns:
            raise ValueError(
                f"concat: node {src.ref!r} is missing key column {on_col!r}. The security master "
                f"exposes a stable `identifier` after resolve — build each sleeve with "
                f"resolve_master so this column exists. Have: {list(d.columns)}"
            )
        if wcol not in d.columns:
            raise ValueError(
                f"concat: node {src.ref!r} is missing weight column {wcol!r}. "
                f"Name your sleeve weight column consistently (or set weight_column in concat). Have: {list(d.columns)}"
            )
        d2 = d.copy()
        w = pd.to_numeric(d2[wcol], errors="coerce").fillna(0.0) * float(src.weight_scale)
        d2[wcol] = w
        pieces.append(d2)
    if not pieces:
        raise ValueError("concat: no source node produced a non-empty DataFrame")
    all_df = pd.concat(pieces, ignore_index=True, sort=False)
    other_cols = [c for c in all_df.columns if c not in (on_col, wcol)]
    agg: dict[str, str] = {wcol: "sum"}
    for c in other_cols:
        agg[c] = "first"
    return all_df.groupby(on_col, as_index=False, sort=False, dropna=False).agg(agg)


# ----------------------------------------------------------------------------------------------------
# Dispatch
# ----------------------------------------------------------------------------------------------------


HandlerFn = Callable[[Any, pd.DataFrame | None, ExecutionContext], pd.DataFrame]

HANDLERS: dict[str, HandlerFn] = {
    "source.master": op_source_master,
    "source.index": op_source_index,
    "source.input": op_source_input,
    "source.ref": op_source_ref,
    "resolve_master": op_resolve_master,
    "select": op_select,
    "filter": op_filter,
    "compute": op_compute,
    "sort": op_sort,
    "top_n": op_top_n,
    "bottom_n": op_bottom_n,
    "normalize": op_normalize,
    "rename": op_rename,
    "difference": op_difference,
    "union": op_union,
    "concat": op_concat,
}


# ----------------------------------------------------------------------------------------------------
# Pipeline runner
# ----------------------------------------------------------------------------------------------------


def _execute_pipeline(ops: list[Op], ctx: ExecutionContext) -> pd.DataFrame | None:
    df: pd.DataFrame | None = None
    for op in ops:
        if op.if_input_present and not ctx.inputs.has(op.if_input_present):
            continue
        handler = HANDLERS.get(op.op)
        if handler is None:
            raise NotImplementedError(f"op {op.op!r} has no handler in MVP")
        typed_args = op.validated_args()
        df = handler(typed_args, df, ctx)
    return df


def execute(strategy: Strategy, ctx: ExecutionContext) -> dict[str, pd.DataFrame | None]:
    """Run the full DAG. Populates ``ctx.node_results`` and returns a copy."""
    order = _topological_order(strategy)
    for name in order:
        ctx.node_results[name] = _execute_pipeline(strategy.nodes[name], ctx)
    return dict(ctx.node_results)


def execute_node(strategy: Strategy, node_name: str, ctx: ExecutionContext) -> pd.DataFrame | None:
    """Run only the slice of the DAG needed to materialize a specific node."""
    if node_name not in strategy.nodes:
        raise ValueError(f"unknown node {node_name!r}")
    order = _topological_order(strategy)
    needed = _ancestors(strategy, node_name) | {node_name}
    for name in order:
        if name not in needed or name in ctx.node_results:
            continue
        ctx.node_results[name] = _execute_pipeline(strategy.nodes[name], ctx)
    return ctx.node_results.get(node_name)


def _ancestors(strategy: Strategy, target: str) -> set[str]:
    out: set[str] = set()
    stack = [target]
    while stack:
        n = stack.pop()
        for op in strategy.nodes.get(n, []):
            for r in _collect_refs(op):
                if r in strategy.nodes and r not in out:
                    out.add(r)
                    stack.append(r)
    return out
