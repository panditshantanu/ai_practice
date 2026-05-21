"""Pydantic models for the primitive operations used inside a strategy node.

Op is a discriminated union keyed by `op`. Each op has a typed `args` payload.
A node is `list[Op]`; the first op in a node is typically a source.

`ref`-style fields (e.g. `concat.sources[i].ref`, `difference.subtract[i].ref`)
point to other named nodes or carry an inline pipeline; see `NodeRef` /
`InlinePipeline` in models.py.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# --- Source op args ---


class SourceMasterArgs(BaseModel):
    """Args for `source.master`."""

    model_config = ConfigDict(extra="forbid")


class SourceIndexArgs(BaseModel):
    """Args for `source.index` (an existing index from the master)."""

    name: str
    as_of: str | None = None
    model_config = ConfigDict(extra="forbid")


class SourceInputArgs(BaseModel):
    """Args for `source.input` (a PM-uploaded file mapped via input_contracts)."""

    input_id: str
    model_config = ConfigDict(extra="forbid")


class SourceRefArgs(BaseModel):
    """Args for `source.ref` (start a node from another named node's output)."""

    name: str
    model_config = ConfigDict(extra="forbid")


# --- Pure transform args ---


class SelectArgs(BaseModel):
    columns: list[str]
    model_config = ConfigDict(extra="forbid")


class FilterArgs(BaseModel):
    where: str
    model_config = ConfigDict(extra="forbid")


class ComputeArgs(BaseModel):
    column: str
    expression: str
    model_config = ConfigDict(extra="forbid")


class AggregateArgs(BaseModel):
    group_by: list[str]
    aggregations: dict[str, str]
    model_config = ConfigDict(extra="forbid")


class SortArgs(BaseModel):
    by: list[str]
    descending: bool = False
    model_config = ConfigDict(extra="forbid")


class TopBottomNArgs(BaseModel):
    n: int = Field(gt=0)
    by: str
    ties: Literal["keep_all", "keep_first"] = "keep_first"
    model_config = ConfigDict(extra="forbid")


class NormalizeArgs(BaseModel):
    column: str
    partition_by: list[str] | None = None
    model_config = ConfigDict(extra="forbid")


class CapArgs(BaseModel):
    column: str
    max: float
    redistribute: Literal["proportional", "uniform", "none"] = "proportional"
    partition_by: list[str] | None = None
    model_config = ConfigDict(extra="forbid")


class ResolveMasterArgs(BaseModel):
    on: Literal["ticker", "isin", "sedol", "cusip"] = "ticker"
    model_config = ConfigDict(extra="forbid")


class RenameArgs(BaseModel):
    mapping: dict[str, str]
    model_config = ConfigDict(extra="forbid")


# --- Multi-DataFrame op args ---
# These take refs (or inline pipelines); the actual NodeRef / InlinePipeline
# types are defined in models.py to keep this file's imports flat.


class JoinArgs(BaseModel):
    right: dict  # NodeRef | InlinePipeline; validated structurally at engine time
    on: list[str] | str
    how: Literal["inner", "left", "right", "outer"] = "left"
    suffixes: tuple[str, str] | None = None
    model_config = ConfigDict(extra="forbid")


class UnionArgs(BaseModel):
    others: list[dict]
    on: list[str] | None = None
    model_config = ConfigDict(extra="forbid")

    @field_validator("on", mode="before")
    @classmethod
    def _coerce_on(cls, v: Any) -> list[str] | None:
        """Accept a single column name (LLMs often pass \"identifier\" instead of [\"identifier\"])."""
        if v is None:
            return None
        if isinstance(v, str):
            return [v]
        if isinstance(v, (list, tuple)):
            return [str(x) for x in v]
        raise TypeError("union on= must be a string or a list of column names")


class IntersectArgs(BaseModel):
    others: list[dict]
    on: str = "identifier"
    model_config = ConfigDict(extra="forbid")


class DifferenceArgs(BaseModel):
    subtract: list[dict]
    on: str = "identifier"
    if_input_present: str | None = None
    on_violation: Literal["remove", "fail", "warn"] = "remove"
    model_config = ConfigDict(extra="forbid")


class ConcatSource(BaseModel):
    ref: str | None = None
    pipeline: list[dict] | None = None
    weight_scale: float = 1.0
    model_config = ConfigDict(extra="forbid")


class ConcatArgs(BaseModel):
    sources: list[ConcatSource]
    """Column present in every source after resolve_master (use master `identifier` to blend
    different file id types: ISIN / SEDOL / etc.)."""
    on: str = "identifier"
    weight_column: str = "weight"
    combine: Literal["weighted_sum", "max", "first", "error"] = "weighted_sum"
    on_overlap: Literal["sum", "max", "first", "error"] = "sum"
    model_config = ConfigDict(extra="forbid")


class UdfArgs(BaseModel):
    name: str
    inputs: list[dict] = Field(default_factory=list)
    args: dict[str, Any] = Field(default_factory=dict)
    model_config = ConfigDict(extra="forbid")


# --- Discriminated Op union ---


OpKind = Literal[
    "source.master",
    "source.index",
    "source.input",
    "source.ref",
    "select",
    "filter",
    "compute",
    "aggregate",
    "sort",
    "top_n",
    "bottom_n",
    "normalize",
    "cap",
    "resolve_master",
    "rename",
    "join",
    "union",
    "intersect",
    "difference",
    "concat",
    "udf",
]


_ARGS_BY_OP: dict[str, type[BaseModel]] = {
    "source.master": SourceMasterArgs,
    "source.index": SourceIndexArgs,
    "source.input": SourceInputArgs,
    "source.ref": SourceRefArgs,
    "select": SelectArgs,
    "filter": FilterArgs,
    "compute": ComputeArgs,
    "aggregate": AggregateArgs,
    "sort": SortArgs,
    "top_n": TopBottomNArgs,
    "bottom_n": TopBottomNArgs,
    "normalize": NormalizeArgs,
    "cap": CapArgs,
    "resolve_master": ResolveMasterArgs,
    "rename": RenameArgs,
    "join": JoinArgs,
    "union": UnionArgs,
    "intersect": IntersectArgs,
    "difference": DifferenceArgs,
    "concat": ConcatArgs,
    "udf": UdfArgs,
}


class Op(BaseModel):
    """A single primitive operation inside a node's pipeline.

    Validation of `args` is delegated to the per-op argument model so we get
    typed args while keeping the union flat. `if_input_present` is a node-level
    short-circuit: when set, the op (and any side-effects on the running
    DataFrame) is skipped if that input was not uploaded.
    """

    op: OpKind
    args: dict[str, Any] = Field(default_factory=dict)
    label: str | None = None
    if_input_present: str | None = None

    model_config = ConfigDict(extra="forbid")

    def validated_args(self) -> BaseModel:
        """Return the typed args model, raising pydantic ValidationError on bad payload."""
        args_cls = _ARGS_BY_OP[self.op]
        return args_cls.model_validate(self.args)
