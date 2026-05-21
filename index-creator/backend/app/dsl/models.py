"""Top-level pydantic models for the strategy JSON document."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.dsl.ops import Op


class NotionalValue(BaseModel):
    amount: float = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    model_config = ConfigDict(extra="forbid")


class ColumnTransform(BaseModel):
    op: Literal["divide_by", "multiply_by"]
    value: float
    reason: str | None = None
    model_config = ConfigDict(extra="forbid")


SemanticRole = Literal[
    "security_identifier",
    "weight",
    "raw_weight",
    "quantity",
    "sector",
    "country",
    "currency",
    "exclusion_reason",
    "notes",
    "ignore",
]


class InputColumn(BaseModel):
    source_name: str
    semantic: SemanticRole
    identifier_type: Literal["ticker", "isin", "sedol", "cusip", "name"] | None = None
    data_type: Literal["string", "number", "boolean"]
    required: bool = True
    transform: ColumnTransform | None = None
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _identifier_type_required_for_id(self) -> "InputColumn":
        if self.semantic == "security_identifier" and self.identifier_type is None:
            raise ValueError("security_identifier columns must declare an identifier_type")
        return self

    @model_validator(mode="after")
    def _transform_requires_numeric(self) -> "InputColumn":
        # Catch the most common LLM mistake: applying a divide_by/multiply_by
        # transform to a string column (typically the security identifier).
        # Reject at contract-declaration time so the agent self-corrects
        # before ever calling preview.
        if self.transform is not None and self.data_type != "number":
            raise ValueError(
                f"column {self.source_name!r} (semantic={self.semantic!r}, "
                f"data_type={self.data_type!r}) cannot have a transform — "
                "transforms (divide_by / multiply_by) only apply to number "
                "columns. Drop the `transform` field, or set data_type='number' "
                "if this column really is numeric."
            )
        return self


class InputContract(BaseModel):
    id: str
    label: str
    description: str | None = None
    required: bool = True
    format_hints: list[str] = Field(default_factory=lambda: ["csv", "xlsx"])
    columns: list[InputColumn]
    skip_rows: int = Field(
        default=0,
        ge=0,
        le=20,
        description=(
            "Number of leading rows to drop from the uploaded file before applying "
            "the column mapping. Set to 1 when row 0 is a header (the agent decides "
            "this from the inspected sample). The engine always reads files with "
            "header=None and synthetic column names (col_1, col_2, ...), so when "
            "the file has a real header that header is just data on row 0 and "
            "should be skipped via this field."
        ),
    )
    model_config = ConfigDict(extra="forbid")

    @field_validator("columns")
    @classmethod
    def _at_least_one_identifier(cls, cols: list[InputColumn]) -> list[InputColumn]:
        if not any(c.semantic == "security_identifier" for c in cols):
            raise ValueError("input contract must declare at least one security_identifier column")
        return cols


class NodeRef(BaseModel):
    """Reference to another named node, used inside multi-DataFrame op args."""

    ref: str
    model_config = ConfigDict(extra="forbid")


class InlinePipeline(BaseModel):
    """An anonymous list of ops used in place of a NodeRef when the second
    DataFrame is only used in one place and doesn't deserve its own node name.
    """

    pipeline: list[Op]
    model_config = ConfigDict(extra="forbid")


class Validations(BaseModel):
    weight_sum_tolerance: float = 0.0001
    require_security_master_resolution: bool = True
    require_price_available: bool = True
    fail_on_restricted_list_overlap: bool = True
    model_config = ConfigDict(extra="forbid")


class OutputSpec(BaseModel):
    columns: list[str]
    formats: list[Literal["csv", "xlsx"]] = Field(default_factory=lambda: ["csv", "xlsx"])
    metadata_sheet: bool = True
    model_config = ConfigDict(extra="forbid")


class Strategy(BaseModel):
    """The full saved strategy document."""

    schema_version: Literal["2.0"]
    name: str = Field(min_length=1)
    description: str = ""
    summary: str = ""
    asset_class: Literal["equity", "fixed_income"] = "equity"
    notional_value: NotionalValue
    price_as_of: str = "latest"

    input_contracts: list[InputContract] = Field(default_factory=list)
    nodes: dict[str, list[Op]]
    output: str

    validations: Validations = Field(default_factory=Validations)
    output_spec: OutputSpec

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _output_node_exists(self) -> "Strategy":
        if self.output not in self.nodes:
            raise ValueError(f"`output` references unknown node {self.output!r}")
        return self

    @model_validator(mode="after")
    def _input_ids_unique(self) -> "Strategy":
        ids = [c.id for c in self.input_contracts]
        if len(ids) != len(set(ids)):
            raise ValueError("input_contracts must have unique ids")
        return self
