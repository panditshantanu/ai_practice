"""Tool functions exposed to the LLM agent.

Each tool is a pure function ``(session, master_adapter, **typed_args) -> result_dict``
with a typed pydantic argument model so we can auto-publish JSON Schema for
the agent's function-calling API. The return value is what the agent (and any
direct caller, e.g. tests) sees.

Tools always check-point the session's builder before mutating, so undo
returns to the prior state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, ClassVar

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from app.agent.errors import humanize
from app.dsl import (
    InputColumn,
    InputContract,
    NotionalValue,
    Op,
)
from app.engine import (
    ExecutionContext,
    InputFileLoader,
    SecurityMasterAdapter,
    build_placeholders,
    execute_node,
)
from app.sessions.session import Session, TraceEntry


# ---- Argument models -----------------------------------------------------------------------------


class _ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetMetadataArgs(_ToolArgs):
    name: str | None = None
    description: str | None = None
    summary: str | None = None
    asset_class: str | None = None
    notional_value: NotionalValue | None = None
    price_as_of: str | None = None


class InspectInputFileArgs(_ToolArgs):
    file_id: str = Field(description="The id returned by the upload endpoint.")


class DeclareInputContractArgs(_ToolArgs):
    file_id: str = Field(description="Upload id returned by inspect_input_file.")
    input_id: str = Field(description="Stable id used by source.input ops, e.g. 'client_weights'.")
    label: str
    description: str | None = None
    required: bool = True
    columns: list[InputColumn]
    skip_rows: int = Field(
        default=0,
        ge=0,
        le=20,
        description=(
            "Number of leading rows to drop from the file at run time. Set to 1 if "
            "row 0 of the inspected sample is the file's real header (e.g. 'SEDOL', "
            "'Weight'). Set to 0 if the file is headerless (e.g. row 0 is an actual "
            "data value like 'T144GC0')."
        ),
    )


class AddNodeArgs(_ToolArgs):
    name: str
    ops: list[Op]


class AppendOpArgs(_ToolArgs):
    name: str
    op: Op


class ReplaceOpArgs(_ToolArgs):
    name: str
    index: int
    op: Op


class RemoveOpArgs(_ToolArgs):
    name: str
    index: int


class RemoveNodeArgs(_ToolArgs):
    name: str


class SetOutputArgs(_ToolArgs):
    name: str


class PreviewArgs(_ToolArgs):
    node: str | None = Field(default=None, description="Node to preview; defaults to the strategy's output.")
    top_n: int = 10


class SaveStrategyArgs(_ToolArgs):
    name: str | None = None


# ---- Tool registry -------------------------------------------------------------------------------


@dataclass
class ToolSpec:
    name: str
    args_model: type[BaseModel]
    description: str
    handler: Callable[..., dict[str, Any]]


_REGISTRY: dict[str, ToolSpec] = {}


def tool(name: str, args_model: type[BaseModel], description: str) -> Callable[[Callable[..., dict[str, Any]]], Callable[..., dict[str, Any]]]:
    def deco(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        _REGISTRY[name] = ToolSpec(name=name, args_model=args_model, description=description, handler=fn)
        return fn

    return deco


def all_tools() -> list[ToolSpec]:
    return list(_REGISTRY.values())


def get_tool(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


# ---- Helpers --------------------------------------------------------------------------------------


def _record(session: Session, tool_name: str, args: BaseModel, rationale: str, result_summary: dict[str, Any] | None = None, error: str | None = None) -> None:
    session.add_trace(
        TraceEntry(
            tool=tool_name,
            arguments=args.model_dump(),
            rationale=rationale,
            result_summary=result_summary,
            error=error,
        )
    )


def _df_summary(df: pd.DataFrame, top_n: int = 10) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "row_count": int(len(df)),
        "columns": list(map(str, df.columns)),
    }
    if len(df) == 0:
        summary["preview_rows"] = []
        return summary

    preview = df.head(top_n).copy()
    for c in preview.columns:
        if pd.api.types.is_extension_array_dtype(preview[c]):
            preview[c] = preview[c].astype(object)
    summary["preview_rows"] = preview.where(pd.notna(preview), None).to_dict(orient="records")

    if "weight" in df.columns:
        try:
            summary["weight_sum"] = float(pd.to_numeric(df["weight"], errors="coerce").sum())
        except Exception:
            pass
    if "sector" in df.columns and "weight" in df.columns:
        try:
            grouped = (
                df.assign(_w=pd.to_numeric(df["weight"], errors="coerce"))
                .groupby("sector", dropna=False)["_w"]
                .sum()
                .sort_values(ascending=False)
                .head(15)
            )
            summary["sector_breakdown"] = [
                {"sector": (None if pd.isna(k) else str(k)), "weight": float(v)} for k, v in grouped.items()
            ]
        except Exception:
            pass
    return summary


# ---- Tool implementations ------------------------------------------------------------------------


@tool(
    "set_strategy_metadata",
    SetMetadataArgs,
    "Set or update top-level strategy fields: name, description, summary, asset_class, notional_value, price_as_of.",
)
def t_set_metadata(session: Session, master: SecurityMasterAdapter, args: SetMetadataArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.set_metadata(
        name=args.name,
        description=args.description,
        summary=args.summary,
        asset_class=args.asset_class,
        notional_value=args.notional_value,
        price_as_of=args.price_as_of,
    )
    summary = {"name": session.builder.name, "notional_value": session.builder.notional_value.model_dump()}
    _record(session, "set_strategy_metadata", args, "Updated strategy metadata.", summary)
    return {"ok": True, **summary}


@tool(
    "inspect_input_file",
    InspectInputFileArgs,
    "Return the synthetic column names + first few rows of an uploaded file so the agent can decide on a column-to-semantic mapping and whether row 0 is a header to skip.",
)
def t_inspect_input_file(session: Session, master: SecurityMasterAdapter, args: InspectInputFileArgs) -> dict[str, Any]:
    upload = session.uploads.get(args.file_id)
    if upload is None:
        raise KeyError(f"file_id {args.file_id!r} not found in this session")
    summary = {
        "file_id": args.file_id,
        "filename": upload.original_filename,
        "headers": upload.headers,
        "sample_rows": upload.sample_rows,
        "row_count": upload.row_count,
        "header_likely": upload.header_likely,
        "original_first_row": upload.original_first_row,
        "guidance": (
            "Files are read with no header inference: the columns above are synthetic "
            "names (col_1, col_2, ...). Look at sample_rows[0] (which is row 0 of the "
            "file) to decide if it is a real header line. If it is, set "
            "skip_rows=1 in declare_input_contract; otherwise skip_rows=0."
        ),
    }
    _record(session, "inspect_input_file", args, "Inspected uploaded file headers + sample rows.", summary)
    return summary


@tool(
    "declare_input_contract",
    DeclareInputContractArgs,
    "Bind an uploaded file to a strategy input contract by recording the column-to-semantic mapping.",
)
def t_declare_input_contract(
    session: Session, master: SecurityMasterAdapter, args: DeclareInputContractArgs
) -> dict[str, Any]:
    if args.file_id not in session.uploads:
        raise KeyError(f"file_id {args.file_id!r} not found")
    contract = InputContract(
        id=args.input_id,
        label=args.label,
        description=args.description,
        required=args.required,
        columns=args.columns,
        skip_rows=args.skip_rows,
    )
    session.checkpoint()
    session.builder.upsert_input_contract(contract)
    session.attach_input_contract(args.file_id, args.input_id)
    summary = {
        "input_id": args.input_id,
        "columns": [c.model_dump() for c in contract.columns],
        "skip_rows": contract.skip_rows,
    }
    _record(session, "declare_input_contract", args, f"Declared input contract {args.input_id!r}.", summary)
    return {"ok": True, **summary}


@tool(
    "add_node",
    AddNodeArgs,
    "Create a new named node with a list of ops, replacing any existing node with the same name.",
)
def t_add_node(session: Session, master: SecurityMasterAdapter, args: AddNodeArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.add_node(args.name, list(args.ops))
    _record(session, "add_node", args, f"Created node {args.name!r}.")
    return {"ok": True, "node": args.name, "op_count": len(args.ops)}


@tool(
    "append_op",
    AppendOpArgs,
    "Append a single op to the end of an existing node's pipeline (or create the node).",
)
def t_append_op(session: Session, master: SecurityMasterAdapter, args: AppendOpArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.append_op(args.name, args.op)
    _record(session, "append_op", args, f"Appended {args.op.op} to node {args.name!r}.")
    return {"ok": True, "node": args.name, "op_count": len(session.builder.nodes[args.name])}


@tool("replace_op", ReplaceOpArgs, "Replace the op at a given index in a node.")
def t_replace_op(session: Session, master: SecurityMasterAdapter, args: ReplaceOpArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.replace_op(args.name, args.index, args.op)
    _record(session, "replace_op", args, f"Replaced op #{args.index} in {args.name!r}.")
    return {"ok": True}


@tool("remove_op", RemoveOpArgs, "Remove the op at a given index in a node.")
def t_remove_op(session: Session, master: SecurityMasterAdapter, args: RemoveOpArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.remove_op(args.name, args.index)
    _record(session, "remove_op", args, f"Removed op #{args.index} from {args.name!r}.")
    return {"ok": True}


@tool("remove_node", RemoveNodeArgs, "Delete an entire node from the strategy.")
def t_remove_node(session: Session, master: SecurityMasterAdapter, args: RemoveNodeArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.remove_node(args.name)
    _record(session, "remove_node", args, f"Removed node {args.name!r}.")
    return {"ok": True}


@tool("set_output", SetOutputArgs, "Set which named node is the strategy's output.")
def t_set_output(session: Session, master: SecurityMasterAdapter, args: SetOutputArgs) -> dict[str, Any]:
    session.checkpoint()
    session.builder.set_output(args.name)
    _record(session, "set_output", args, f"Set strategy output to {args.name!r}.")
    return {"ok": True, "output": args.name}


@tool(
    "preview",
    PreviewArgs,
    "Run the engine and return a preview of a node's DataFrame (defaults to the strategy output).",
)
def t_preview(session: Session, master: SecurityMasterAdapter, args: PreviewArgs) -> dict[str, Any]:
    node_name = args.node or session.builder.output
    if node_name is None:
        h = humanize(
            "No node was specified and the strategy hasn't picked an output yet. "
            "Call `set_output` to mark the final node, then preview again.",
            context="preview",
        )
        return {"ok": False, "error": h["friendly"], "error_detail": h["detail"]}
    if node_name not in session.builder.nodes:
        h = humanize(f"unknown node {node_name!r}", context="preview")
        return {"ok": False, "error": h["friendly"], "error_detail": h["detail"]}

    try:
        strategy = session.builder.to_strategy()
    except Exception as exc:
        h = humanize(exc, context="preview:build")
        return {
            "ok": False,
            "error": "Strategy isn't ready to run yet: " + h["friendly"],
            "error_detail": h["detail"],
        }

    ctx = ExecutionContext(
        strategy=strategy,
        master=master,
        inputs=InputFileLoader(session.uploads_by_input_id()),
        contracts_by_id={c.id: c for c in strategy.input_contracts},
        placeholders=build_placeholders(strategy),
    )
    try:
        df = execute_node(strategy, node_name, ctx)
    except Exception as exc:
        h = humanize(exc, context="preview:execute")
        _record(session, "preview", args, f"Preview of {node_name!r} failed.", error=h["friendly"])
        return {
            "ok": False,
            "error": h["friendly"],
            "error_detail": h["detail"],
            "hint": h.get("hint", ""),
            "node": node_name,
        }

    if df is None:
        h = humanize(f"node {node_name!r} produced no DataFrame", context="preview")
        return {
            "ok": False,
            "error": h["friendly"],
            "error_detail": h["detail"],
            "node": node_name,
        }

    summary = {"node": node_name, **_df_summary(df, top_n=args.top_n)}
    _record(session, "preview", args, f"Previewed node {node_name!r}.", summary)
    return {"ok": True, **summary}


@tool("undo_last", _ToolArgs, "Undo the most recent mutating tool call.")
def t_undo_last(session: Session, master: SecurityMasterAdapter, args: _ToolArgs) -> dict[str, Any]:
    ok = session.undo()
    _record(session, "undo_last", args, "Reverted last mutating change.", {"reverted": ok})
    return {"ok": ok}


@tool(
    "save_strategy",
    SaveStrategyArgs,
    "Validate the current builder and save it to disk as <name>.json. Returns the saved file path.",
)
def t_save_strategy(session: Session, master: SecurityMasterAdapter, args: SaveStrategyArgs) -> dict[str, Any]:
    raise NotImplementedError("save_strategy is wired through the API layer; the agent does not call this directly.")


# ---- Class-level marker ---------------------------------------------------------------------------


class _RegisteredTools:
    REGISTRY: ClassVar[dict[str, ToolSpec]] = _REGISTRY
