"""Per-session state. In-memory only — not persisted across server restarts."""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.sessions.builder import StrategyBuilder


@dataclass
class ChatMessage:
    role: str  # "user" | "agent" | "system"
    content: str
    """User-visible text (Chat); chain-of-thought is stored separately for the Reasoning tab."""
    reasoning: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class TraceEntry:
    tool: str
    arguments: dict[str, Any]
    rationale: str
    result_summary: dict[str, Any] | None = None
    error: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class UploadRecord:
    input_id: str | None
    original_filename: str
    stored_path: Path
    headers: list[str]
    sample_rows: list[dict[str, Any]]
    row_count: int
    header_likely: bool = False
    original_first_row: list[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class Session:
    def __init__(self, session_id: str, uploads_dir: Path) -> None:
        self.id = session_id
        self.uploads_dir = uploads_dir
        self.uploads_dir.mkdir(parents=True, exist_ok=True)

        self.builder = StrategyBuilder()
        self.uploads: dict[str, UploadRecord] = {}  # keyed by file_id (one record per upload)
        self.upload_id_to_input: dict[str, str] = {}  # file_id -> input_id once contract declared
        self.history: list[dict[str, Any]] = []  # builder snapshots for undo
        self.messages: list[ChatMessage] = []
        self.trace: list[TraceEntry] = []

    # ---- snapshots / undo ----------------------------------------------------------------------

    def checkpoint(self) -> None:
        self.history.append(self.builder.snapshot())

    def undo(self) -> bool:
        if not self.history:
            return False
        snap = self.history.pop()
        self.builder.restore(snap)
        return True

    # ---- uploads -------------------------------------------------------------------------------

    def register_upload(self, record: UploadRecord) -> str:
        file_id = str(uuid.uuid4())
        self.uploads[file_id] = record
        return file_id

    def attach_input_contract(self, file_id: str, input_id: str) -> None:
        if file_id not in self.uploads:
            raise KeyError(file_id)
        self.uploads[file_id].input_id = input_id
        self.upload_id_to_input[file_id] = input_id

    def uploads_by_input_id(self) -> dict[str, Path]:
        out: dict[str, Path] = {}
        for record in self.uploads.values():
            if record.input_id:
                out[record.input_id] = record.stored_path
        return out

    # ---- chat / trace --------------------------------------------------------------------------

    def add_message(self, role: str, content: str, *, reasoning: str | None = None) -> ChatMessage:
        msg = ChatMessage(role=role, content=content, reasoning=reasoning)
        self.messages.append(msg)
        return msg

    def add_trace(self, entry: TraceEntry) -> None:
        self.trace.append(entry)

    # ---- view ----------------------------------------------------------------------------------

    def to_view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "builder": self.builder.to_partial_dict(),
            "is_complete": self.builder.is_complete(),
            "uploads": [
                {
                    "file_id": fid,
                    "input_id": rec.input_id,
                    "filename": rec.original_filename,
                    "headers": rec.headers,
                    "sample_rows": rec.sample_rows,
                    "row_count": rec.row_count,
                    "header_likely": rec.header_likely,
                    "original_first_row": rec.original_first_row,
                }
                for fid, rec in self.uploads.items()
            ],
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    "reasoning": m.reasoning,
                    "timestamp": m.timestamp.isoformat(),
                }
                for m in self.messages
            ],
            "trace": [
                {
                    "tool": t.tool,
                    "arguments": t.arguments,
                    "rationale": t.rationale,
                    "result_summary": t.result_summary,
                    "error": t.error,
                    "timestamp": t.timestamp.isoformat(),
                }
                for t in self.trace
            ],
        }


# ---- in-memory store -----------------------------------------------------------------------------


class SessionStore:
    def __init__(self, uploads_root: Path) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self._uploads_root = uploads_root

    def create(self) -> Session:
        with self._lock:
            sid = str(uuid.uuid4())
            session = Session(sid, self._uploads_root / sid)
            self._sessions[sid] = session
            return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get(session_id)

    def get_or_404(self, session_id: str) -> Session:
        s = self.get(session_id)
        if s is None:
            raise KeyError(f"session {session_id!r} not found")
        return s

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None
