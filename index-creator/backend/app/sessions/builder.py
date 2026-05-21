"""StrategyBuilder: a mutable in-memory mirror of the strategy JSON.

Differs from `Strategy` in three ways:
- All fields are optional / can be partially filled.
- Mutations are recorded so we can undo.
- ``to_strategy()`` validates and returns a fully-typed `Strategy`, raising
  pydantic validation errors when something is missing.
"""
from __future__ import annotations

import copy
from typing import Any

from pydantic import ValidationError

from app.dsl import (
    InputContract,
    NotionalValue,
    Op,
    OutputSpec,
    Strategy,
    Validations,
)


DEFAULT_OUTPUT_COLUMNS = [
    "identifier",
    "ticker",
    "name",
    "weight",
    "price",
    "currency",
    "quantity",
    "sector",
    "country",
]


class StrategyBuilder:
    def __init__(self) -> None:
        self.name: str = ""
        self.description: str = ""
        self.summary: str = ""
        self.asset_class: str = "equity"
        self.notional_value: NotionalValue = NotionalValue(amount=100_000_000.0, currency="USD")
        self.price_as_of: str = "latest"

        self.input_contracts: list[InputContract] = []
        self.nodes: dict[str, list[Op]] = {}
        self.output: str | None = None

        self.validations: Validations = Validations()
        self.output_spec: OutputSpec = OutputSpec(columns=list(DEFAULT_OUTPUT_COLUMNS))

    # ---- snapshots / undo ----------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "summary": self.summary,
            "asset_class": self.asset_class,
            "notional_value": self.notional_value.model_copy(),
            "price_as_of": self.price_as_of,
            "input_contracts": [c.model_copy(deep=True) for c in self.input_contracts],
            "nodes": {k: [o.model_copy(deep=True) for o in v] for k, v in self.nodes.items()},
            "output": self.output,
            "validations": self.validations.model_copy(),
            "output_spec": self.output_spec.model_copy(deep=True),
        }

    def restore(self, snapshot: dict[str, Any]) -> None:
        for key, value in snapshot.items():
            setattr(self, key, copy.deepcopy(value))

    # ---- metadata mutations --------------------------------------------------------------------

    def set_metadata(
        self,
        name: str | None = None,
        description: str | None = None,
        summary: str | None = None,
        asset_class: str | None = None,
        notional_value: NotionalValue | dict[str, Any] | None = None,
        price_as_of: str | None = None,
    ) -> None:
        if name is not None:
            self.name = name
        if description is not None:
            self.description = description
        if summary is not None:
            self.summary = summary
        if asset_class is not None:
            self.asset_class = asset_class
        if notional_value is not None:
            self.notional_value = (
                notional_value
                if isinstance(notional_value, NotionalValue)
                else NotionalValue.model_validate(notional_value)
            )
        if price_as_of is not None:
            self.price_as_of = price_as_of

    # ---- input contracts -----------------------------------------------------------------------

    def upsert_input_contract(self, contract: InputContract) -> None:
        for i, existing in enumerate(self.input_contracts):
            if existing.id == contract.id:
                self.input_contracts[i] = contract
                return
        self.input_contracts.append(contract)

    def remove_input_contract(self, input_id: str) -> bool:
        before = len(self.input_contracts)
        self.input_contracts = [c for c in self.input_contracts if c.id != input_id]
        return len(self.input_contracts) != before

    # ---- nodes / ops ---------------------------------------------------------------------------

    def add_node(self, name: str, ops: list[Op]) -> None:
        if not name:
            raise ValueError("node name must be non-empty")
        self.nodes[name] = list(ops)

    def append_op(self, name: str, op: Op) -> None:
        self.nodes.setdefault(name, []).append(op)

    def replace_op(self, name: str, index: int, op: Op) -> None:
        ops = self.nodes.get(name)
        if ops is None or not (0 <= index < len(ops)):
            raise IndexError(f"node {name!r} op #{index} not found")
        ops[index] = op

    def remove_op(self, name: str, index: int) -> None:
        ops = self.nodes.get(name)
        if ops is None or not (0 <= index < len(ops)):
            raise IndexError(f"node {name!r} op #{index} not found")
        ops.pop(index)
        if not ops:
            self.nodes.pop(name, None)
            if self.output == name:
                self.output = None

    def remove_node(self, name: str) -> None:
        self.nodes.pop(name, None)
        if self.output == name:
            self.output = None

    def set_output(self, name: str) -> None:
        if name not in self.nodes:
            raise ValueError(f"cannot set output to unknown node {name!r}")
        self.output = name

    # ---- serialization -------------------------------------------------------------------------

    def to_partial_dict(self) -> dict[str, Any]:
        """A JSON-serializable view that doesn't require the strategy to be complete."""
        return {
            "schema_version": "2.0",
            "name": self.name,
            "description": self.description,
            "summary": self.summary,
            "asset_class": self.asset_class,
            "notional_value": self.notional_value.model_dump(),
            "price_as_of": self.price_as_of,
            "input_contracts": [c.model_dump() for c in self.input_contracts],
            "nodes": {k: [o.model_dump(exclude_none=True) for o in v] for k, v in self.nodes.items()},
            "output": self.output,
            "validations": self.validations.model_dump(),
            "output_spec": self.output_spec.model_dump(),
        }

    def to_strategy(self) -> Strategy:
        return Strategy.model_validate(self.to_partial_dict())

    def is_complete(self) -> tuple[bool, list[str]]:
        """Return ``(is_complete, missing)``. If incomplete, ``missing`` lists what's needed."""
        missing: list[str] = []
        if not self.name:
            missing.append("name")
        if not self.nodes:
            missing.append("at least one node")
        if not self.output:
            missing.append("output (which node to export)")
        elif self.output not in self.nodes:
            missing.append(f"output references unknown node {self.output!r}")
        try:
            self.to_strategy()
        except ValidationError as exc:
            missing.extend(str(e["msg"]) for e in exc.errors())
        return (not missing, missing)
