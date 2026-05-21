"""HTTP routes for sessions, uploads, previews, tools and saving."""
from __future__ import annotations

import csv as _csv
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field

from app.agent import run as run_agent
from app.agent.errors import humanize
from app.deps import security_master, session_store
from app.engine import SecurityMasterAdapter
from app.sessions import Session, SessionStore, UploadRecord
from app.sessions.tools import all_tools, get_tool
from app.settings import get_settings

router = APIRouter(prefix="/sessions", tags=["sessions"])


# ---- helpers --------------------------------------------------------------------------------------


def _get_session(session_id: str, store: SessionStore = Depends(session_store)) -> Session:
    s = store.get(session_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"session {session_id!r} not found")
    return s


def _safe_filename(name: str) -> str:
    base = Path(name).name
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", base) or "upload.bin"


def _synthetic_column_names(n: int) -> list[str]:
    return [f"col_{i + 1}" for i in range(n)]


def _detect_csv_has_header(path: Path) -> bool:
    """Heuristic: stdlib's csv.Sniffer says whether the first row looks like
    a header. Falls back to False (treat as data) if the sniffer is uncertain.
    """
    try:
        sample = path.read_text(encoding="utf-8", errors="replace")[:8192]
        if not sample.strip():
            return False
        return _csv.Sniffer().has_header(sample)
    except Exception:
        return False


def _read_headers_and_sample(
    path: Path, limit: int = 5
) -> tuple[list[str], list[dict[str, Any]], int, bool, list[str]]:
    """Always read PM uploads with `header=None` and return synthetic column
    names (``col_1``, ``col_2``, ...). The agent looks at ``sample_rows`` and
    ``header_likely`` to decide whether row 0 is a real header that should be
    skipped (declared via ``skip_rows`` on the input contract).

    Returns (headers, sample_rows, row_count, header_likely, original_first_row).
    """
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv", ".txt"):
        df = pd.read_csv(path, dtype="string", header=None, nrows=limit + 1)
        full_count = sum(1 for line in path.open(encoding="utf-8") if line.strip())
        header_likely = _detect_csv_has_header(path)
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(path, dtype="string", header=None, nrows=limit + 1)
        full_count = len(pd.read_excel(path, dtype="string", header=None))
        header_likely = False  # XLSX files almost always have headers; agent decides from sample
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"unsupported file extension {ext!r}")

    cols = _synthetic_column_names(df.shape[1])
    df.columns = cols
    head = df.head(limit)
    sample = head.where(pd.notna(head), None).to_dict(orient="records")
    first_row: list[str]
    if not df.empty:
        first_row = ["" if pd.isna(v) else str(v) for v in df.iloc[0].tolist()]
    else:
        first_row = []
    return cols, sample, max(full_count, 0), bool(header_likely), first_row


# ---- request/response models ----------------------------------------------------------------------


class SessionCreated(BaseModel):
    session_id: str


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    model_config = ConfigDict(extra="forbid")


class MessageIn(BaseModel):
    text: str
    model_config = ConfigDict(extra="forbid")


class SaveIn(BaseModel):
    name: str | None = None
    overwrite: bool = False
    model_config = ConfigDict(extra="forbid")


# ---- session CRUD ---------------------------------------------------------------------------------


@router.post("", response_model=SessionCreated)
def create_session(store: SessionStore = Depends(session_store)) -> SessionCreated:
    s = store.create()
    return SessionCreated(session_id=s.id)


@router.get("/{session_id}")
def get_session(session: Session = Depends(_get_session)) -> dict[str, Any]:
    return session.to_view()


@router.delete("/{session_id}")
def delete_session(session_id: str, store: SessionStore = Depends(session_store)) -> dict[str, Any]:
    return {"deleted": store.delete(session_id)}


# ---- uploads --------------------------------------------------------------------------------------


@router.post("/{session_id}/uploads")
async def upload_file(
    session_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(_get_session),
) -> dict[str, Any]:
    safe = _safe_filename(file.filename or "upload.bin")
    dest = session.uploads_dir / safe
    contents = await file.read()
    dest.write_bytes(contents)

    try:
        headers, sample, count, header_likely, first_row = _read_headers_and_sample(dest)
    except HTTPException:
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        friendly = humanize(exc, context="upload")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=friendly["friendly"]) from exc

    record = UploadRecord(
        input_id=None,
        original_filename=file.filename or safe,
        stored_path=dest,
        headers=headers,
        sample_rows=sample,
        row_count=count,
        header_likely=header_likely,
        original_first_row=first_row,
    )
    file_id = session.register_upload(record)
    return {
        "file_id": file_id,
        "filename": record.original_filename,
        "headers": headers,
        "sample_rows": sample,
        "row_count": count,
        "header_likely": header_likely,
        "original_first_row": first_row,
    }


# ---- tool dispatch --------------------------------------------------------------------------------


@router.post("/{session_id}/tools/{tool_name}")
def invoke_tool(
    tool_name: str,
    args: dict[str, Any],
    session: Session = Depends(_get_session),
    master: SecurityMasterAdapter = Depends(security_master),
) -> dict[str, Any]:
    spec = get_tool(tool_name)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown tool {tool_name!r}")
    try:
        typed = spec.args_model.model_validate(args)
    except Exception as exc:
        h = humanize(exc, context=f"tool:{tool_name}:args")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=h["friendly"]) from exc
    try:
        return spec.handler(session, master, typed)
    except (ValueError, KeyError, IndexError, FileNotFoundError) as exc:
        h = humanize(exc, context=f"tool:{tool_name}")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=h["friendly"]) from exc


@router.get("/_meta/tools")
def list_tools() -> list[dict[str, Any]]:
    """Discovery endpoint: enumerates the registered tool functions."""
    return [
        {
            "name": t.name,
            "description": t.description,
            "args_schema": t.args_model.model_json_schema(),
        }
        for t in all_tools()
    ]


# ---- preview --------------------------------------------------------------------------------------


@router.get("/{session_id}/preview")
def preview(
    session: Session = Depends(_get_session),
    master: SecurityMasterAdapter = Depends(security_master),
    node: str | None = None,
    top_n: int = 10,
) -> dict[str, Any]:
    spec = get_tool("preview")
    assert spec is not None
    args = spec.args_model.model_validate({"node": node, "top_n": top_n})
    return spec.handler(session, master, args)


# ---- chat (placeholder for step 3 — agent loop wires in here) -------------------------------------


@router.post("/{session_id}/messages")
def post_message(
    body: MessageIn,
    session: Session = Depends(_get_session),
    master: SecurityMasterAdapter = Depends(security_master),
) -> dict[str, Any]:
    """Route a user message through the LLM agent.

    The agent loop appends the user message and the final assistant message
    to ``session.messages`` and records each tool call in ``session.trace``.
    The full state (including any builder mutations and reasoning trace) is
    returned so the UI can re-render in a single round trip.
    """
    result = run_agent(session, master, body.text)
    return {
        "reply": result["text"],
        "tool_results": result["tool_results"],
        "error": result.get("error", False),
        "reasoning": result.get("reasoning"),
        "state": session.to_view(),
    }


# ---- save -----------------------------------------------------------------------------------------


@router.post("/{session_id}/save")
def save_strategy(
    body: SaveIn,
    session: Session = Depends(_get_session),
) -> dict[str, Any]:
    if body.name is not None:
        session.builder.set_metadata(name=body.name)
    try:
        strategy = session.builder.to_strategy()
    except Exception as exc:
        h = humanize(exc, context="save")
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Strategy isn't ready to save: " + h["friendly"],
        ) from exc

    settings = get_settings()
    settings.strategies_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", strategy.name).strip("._") or "strategy"
    target = settings.strategies_dir / f"{safe}.json"
    if target.exists() and not body.overwrite:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"strategy file {target.name} already exists; pass overwrite=true to replace.",
        )

    payload = json.loads(strategy.model_dump_json(by_alias=False))
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"ok": True, "path": str(target), "name": strategy.name}
