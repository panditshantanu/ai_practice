"""Data adapters: security master, prices, and input file loading.

Adapters are pluggable so the same engine can run against the local-JSON
mock today and a real DB tomorrow without touching op handlers.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterable

import pandas as pd

from app.dsl.models import InputColumn, InputContract


# ---- Security master ----------------------------------------------------------------------------


class SecurityMasterAdapter(ABC):
    """Read-only access to security-level master data."""

    @abstractmethod
    def all(self) -> pd.DataFrame:
        """Return the full master as a DataFrame (one row per security)."""

    @abstractmethod
    def by(self, identifier_kind: str, values: Iterable[str]) -> pd.DataFrame:
        """Look up a list of identifiers; rows for unknown ids are dropped (caller validates)."""


class JsonFileSecurityMasterAdapter(SecurityMasterAdapter):
    """Reads `mocks/security_master.json` and serves it as a DataFrame."""

    SUPPORTED_KINDS = {"identifier", "ticker", "isin", "sedol", "cusip", "name"}

    def __init__(self, path: Path) -> None:
        self.path = path
        self._df: pd.DataFrame | None = None

    def _load(self) -> pd.DataFrame:
        if self._df is not None:
            return self._df
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        secs = raw.get("securities", [])
        df = pd.DataFrame(secs)
        for col in ("ticker", "isin", "sedol", "cusip", "identifier", "currency", "price_currency"):
            if col in df.columns:
                df[col] = df[col].astype("string")
        self._df = df
        return df

    def all(self) -> pd.DataFrame:
        return self._load().copy()

    def by(self, identifier_kind: str, values: Iterable[str]) -> pd.DataFrame:
        if identifier_kind not in self.SUPPORTED_KINDS:
            raise ValueError(f"unsupported identifier kind: {identifier_kind!r}")
        df = self._load()
        if identifier_kind not in df.columns:
            raise ValueError(f"master has no column {identifier_kind!r}")
        wanted = pd.Series(list(values), dtype="string")
        return df[df[identifier_kind].isin(wanted)].copy()


# ---- Input files (CSV / XLSX) -------------------------------------------------------------------


class InputFileLoader:
    """Reads a PM-uploaded file and applies an `InputContract`'s column mapping.

    Files are ALWAYS read with ``header=None`` and given synthetic column
    names (``col_1``, ``col_2``, ...) — the agent decides at authoring time
    whether row 0 is a real header (which it then drops via the contract's
    ``skip_rows`` field). This lets the system handle headerless CSVs,
    out-of-order columns, and weirdly-named headers uniformly.

    After load, the DataFrame has:
      - The `security_identifier` column renamed to its `identifier_type`
        (e.g. `ticker`, `isin`).
      - Other semantic columns renamed to the semantic role (`weight`,
        `raw_weight`, `quantity`, `sector`, `country`, `currency`,
        `exclusion_reason`, `notes`).
      - `ignore` columns dropped.
      - Any `transform` clauses (e.g. `divide_by`, `multiply_by`) applied.
      - ``skip_rows`` leading rows already removed.
    """

    def __init__(self, uploads: dict[str, Path]) -> None:
        self.uploads = uploads

    def has(self, input_id: str) -> bool:
        return input_id in self.uploads

    def load(self, input_id: str, contract: InputContract) -> pd.DataFrame:
        if input_id not in self.uploads:
            raise FileNotFoundError(f"no upload registered for input_id {input_id!r}")
        path = self.uploads[input_id]
        ext = path.suffix.lower()
        if ext in (".csv", ".tsv", ".txt"):
            df = pd.read_csv(path, dtype="string", header=None)
        elif ext in (".xlsx", ".xls"):
            df = pd.read_excel(path, dtype="string", header=None)
        else:
            raise ValueError(f"unsupported input file extension: {ext}")
        df.columns = [f"col_{i + 1}" for i in range(df.shape[1])]
        if contract.skip_rows > 0:
            df = df.iloc[contract.skip_rows:].reset_index(drop=True)
        return self._apply_contract(df, contract)

    def _apply_contract(self, df: pd.DataFrame, contract: InputContract) -> pd.DataFrame:
        present_columns = {c.lower(): c for c in df.columns}
        kept: dict[str, pd.Series] = {}

        for col in contract.columns:
            actual = present_columns.get(col.source_name.lower())
            if actual is None:
                if col.required:
                    raise ValueError(
                        f"input contract {contract.id!r}: required column "
                        f"{col.source_name!r} missing from the uploaded file. "
                        f"The file has {len(df.columns)} column(s): "
                        f"{list(df.columns)}. Pick one of those as the source_name."
                    )
                continue
            if col.semantic == "ignore":
                continue

            target_col = self._target_name_for(col)
            series = self._coerce_dtype(df[actual], col)
            series = self._apply_transform(series, col)
            kept[target_col] = series

        return pd.DataFrame(kept)

    @staticmethod
    def _target_name_for(col: InputColumn) -> str:
        if col.semantic == "security_identifier":
            assert col.identifier_type is not None
            return col.identifier_type
        return col.semantic

    @staticmethod
    def _coerce_dtype(s: pd.Series, col: InputColumn) -> pd.Series:
        if col.data_type == "number":
            return pd.to_numeric(s, errors="coerce").astype(float)
        if col.data_type == "boolean":
            return s.map(
                {"true": True, "True": True, "TRUE": True, "1": True, "false": False, "False": False, "FALSE": False, "0": False}
            ).astype("boolean")
        return s.astype("string")

    @staticmethod
    def _apply_transform(s: pd.Series, col: InputColumn) -> pd.Series:
        if col.transform is None:
            return s
        if col.data_type != "number":
            raise ValueError(
                f"input contract column {col.source_name!r}: transform is only valid on numeric columns"
            )
        if col.transform.op == "divide_by":
            return s / col.transform.value
        if col.transform.op == "multiply_by":
            return s * col.transform.value
        raise ValueError(f"unsupported transform op: {col.transform.op}")
