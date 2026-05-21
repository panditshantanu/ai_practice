"""Agent loop: send the user's message to the LLM with the tools attached,
dispatch any tool calls, append tool results, and iterate until the model
returns a final text response (or we hit the safety cap).

The agent has access to ALL session state through the typed tool layer; it
doesn't manipulate the builder directly.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.agent.cot import split_reply_and_thinking
from app.agent.client import (
    CloudUnavailable,
    DaemonUnreachable,
    chat,
)
from app.agent.errors import humanize
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools_schema import build_tool_schemas
from app.engine import SecurityMasterAdapter
from app.sessions import Session
from app.sessions.tools import get_tool

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 8


class AgentError(RuntimeError):
    """Raised when the agent loop fails irrecoverably (e.g. LLM unreachable)."""


# ---- helpers --------------------------------------------------------------------------------------


def _build_session_state_summary(session: Session) -> str:
    """Format a compact, always-current view of session state for the LLM.

    The agent has no innate visibility into uploaded files, the current builder,
    or which contracts are bound. This summary is regenerated each turn and
    inserted as a `system` message right after the static system prompt so the
    agent always sees the freshest state.
    """
    lines: list[str] = ["# Current session state (auto-refreshed each turn)"]

    # Uploads ---------------------------------------------------------------------------------
    lines.append("\n## Uploaded files")
    lines.append(
        "(Files are read with header=None and synthetic column names col_1, col_2, ... "
        "Look at sample_rows[0] to decide if it's a header to skip via skip_rows.)"
    )
    if not session.uploads:
        lines.append("(none)")
    else:
        for fid, rec in session.uploads.items():
            status = (
                f"bound to input_contract '{rec.input_id}'"
                if rec.input_id
                else "NOT yet bound — call inspect_input_file then declare_input_contract"
            )
            header_hint = (
                "row 0 LOOKS LIKE a header (sniffer says yes) — most likely set skip_rows=1"
                if rec.header_likely
                else "row 0 looks like data (sniffer says no header) — most likely set skip_rows=0"
            )
            lines.append(
                f"- file_id={fid} | filename={rec.original_filename} | "
                f"rows={rec.row_count} | columns={rec.headers} | "
                f"first_row_values={rec.original_first_row} | "
                f"hint: {header_hint} | status: {status}"
            )
            if rec.sample_rows:
                preview = json.dumps(rec.sample_rows[:3], default=str)
                lines.append(f"  sample (first 3 rows): {preview}")

    # Input contracts -------------------------------------------------------------------------
    lines.append("\n## Declared input contracts")
    contracts = session.builder.input_contracts
    if not contracts:
        lines.append("(none)")
    else:
        for c in contracts:
            cols = [
                f"{col.source_name}->{col.semantic}"
                + (f"({col.identifier_type})" if col.identifier_type else "")
                for col in c.columns
            ]
            lines.append(
                f"- id={c.id} | required={c.required} | skip_rows={c.skip_rows} | "
                f"mapping=[{', '.join(cols)}]"
            )

    # Strategy outline ------------------------------------------------------------------------
    lines.append("\n## Strategy")
    b = session.builder
    lines.append(
        f"- name: {b.name or '(unset)'} | notional: {b.notional_value.amount} {b.notional_value.currency} "
        f"| asset_class: {b.asset_class}"
    )
    if not b.nodes:
        lines.append("- nodes: (none)")
    else:
        for name, ops in b.nodes.items():
            ops_brief = ", ".join(o.op for o in ops)
            marker = " [output]" if name == b.output else ""
            lines.append(f"- node '{name}'{marker}: [{ops_brief}]")
    if b.output and b.output not in b.nodes:
        lines.append(f"- output references missing node '{b.output}'")

    return "\n".join(lines)


def _build_history(session: Session) -> list[dict[str, Any]]:
    """Convert the session's persisted messages into Ollama chat-format messages."""
    history: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": _build_session_state_summary(session)},
    ]
    for msg in session.messages:
        role = "user" if msg.role == "user" else "assistant" if msg.role == "agent" else "system"
        history.append({"role": role, "content": msg.content})
    return history


def _coerce_tool_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"_raw": raw}
    return {}


def _dispatch_tool(
    session: Session,
    master: SecurityMasterAdapter,
    name: str,
    raw_args: Any,
) -> dict[str, Any]:
    spec = get_tool(name)
    if spec is None:
        h = humanize(f"unknown tool {name!r}", context=f"tool:{name}")
        return {"ok": False, "error": h["friendly"], "error_detail": h["detail"], "hint": h.get("hint", "")}
    args = _coerce_tool_args(raw_args)
    try:
        typed = spec.args_model.model_validate(args)
    except Exception as exc:  # pydantic validation error
        h = humanize(exc, context=f"tool:{name}:args")
        return {"ok": False, "error": h["friendly"], "error_detail": h["detail"], "hint": h.get("hint", "")}
    try:
        return spec.handler(session, master, typed)
    except Exception as exc:
        h = humanize(exc, context=f"tool:{name}")
        return {"ok": False, "error": h["friendly"], "error_detail": h["detail"], "hint": h.get("hint", "")}


def _normalize_message(msg: Any) -> dict[str, Any]:
    if hasattr(msg, "model_dump"):
        return msg.model_dump()
    if isinstance(msg, dict):
        return dict(msg)
    return {"role": "assistant", "content": str(msg)}


def _extract_tool_calls(message: dict[str, Any]) -> list[dict[str, Any]]:
    calls = message.get("tool_calls") or []
    out: list[dict[str, Any]] = []
    for c in calls:
        if hasattr(c, "model_dump"):
            c = c.model_dump()
        if not isinstance(c, dict):
            continue
        function = c.get("function") or {}
        if hasattr(function, "model_dump"):
            function = function.model_dump()
        out.append(
            {
                "id": c.get("id"),
                "name": function.get("name"),
                "arguments": function.get("arguments"),
            }
        )
    return out


# ---- main entry -----------------------------------------------------------------------------------


def run(session: Session, master: SecurityMasterAdapter, user_text: str) -> dict[str, Any]:
    """Append the user message, run the agent loop, and return the final reply.

    Side effects: appends to ``session.messages`` (user + final agent message),
    appends to ``session.trace`` for every tool call (via the tool layer).
    """
    session.add_message("user", user_text)
    history = _build_history(session)
    tool_schemas = build_tool_schemas()

    final_text = ""
    last_tool_results: list[dict[str, Any]] = []

    for iteration in range(MAX_ITERATIONS):
        try:
            response = chat(messages=history, tools=tool_schemas)
        except DaemonUnreachable as exc:
            logger.exception("Ollama daemon unreachable")
            err = (
                f"I couldn't reach the local Ollama daemon. {exc} "
                "Start it (e.g. `ollama serve`) and resend your message."
            )
            session.add_message("agent", err)
            return {"text": err, "tool_results": last_tool_results, "error": True}
        except CloudUnavailable as exc:
            logger.exception("Ollama Cloud unavailable")
            err = (
                f"Ollama Cloud was unavailable: {exc} "
                "If this keeps happening, switch to a different model in `backend/.env` "
                "(`OLLAMA_MODEL=...`) or re-run `ollama signin`."
            )
            session.add_message("agent", err)
            return {"text": err, "tool_results": last_tool_results, "error": True}
        except Exception as exc:
            logger.exception("LLM call failed")
            err = (
                f"The LLM call failed unexpectedly ({type(exc).__name__}: {exc}). "
                "Please retry; if it persists, check the backend logs."
            )
            session.add_message("agent", err)
            return {"text": err, "tool_results": last_tool_results, "error": True}

        message = _normalize_message(response.get("message", {}))
        history.append({k: v for k, v in message.items() if k in ("role", "content", "tool_calls")})

        tool_calls = _extract_tool_calls(message)
        if not tool_calls:
            final_text = (message.get("content") or "").strip()
            break

        for call in tool_calls:
            name = call.get("name") or ""
            result = _dispatch_tool(session, master, name, call.get("arguments"))
            last_tool_results.append({"tool": name, "result": result})
            history.append(
                {
                    "role": "tool",
                    "name": name,
                    "content": json.dumps(result, default=str)[:8000],
                }
            )
    else:
        final_text = (
            "I stopped because I hit the maximum tool-call iteration limit. "
            "The strategy may be partially built; you can ask me to continue."
        )

    if not final_text:
        final_text = "(no further response)"
    user_visible, thinking = split_reply_and_thinking(final_text)
    if not user_visible.strip() and thinking:
        user_visible = "I've written out my plan in the Reasoning tab for this turn."
    session.add_message("agent", user_visible, reasoning=thinking)
    return {
        "text": user_visible,
        "tool_results": last_tool_results,
        "error": False,
        "reasoning": thinking,
    }
