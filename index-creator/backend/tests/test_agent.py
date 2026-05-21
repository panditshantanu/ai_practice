"""Agent layer tests.

The Ollama call is monkey-patched so these tests run offline. Two scenarios:
1. Tool schemas generate without error and contain the registered tools.
2. The agent loop dispatches a tool call returned by the (mocked) LLM and
   appends the right messages / trace entries to the session.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import app.agent.loop as agent_loop
from app.agent import build_tool_schemas
from app.agent.loop import _build_session_state_summary
from app.engine import JsonFileSecurityMasterAdapter
from app.sessions import Session, UploadRecord

REPO_ROOT = Path(__file__).resolve().parents[2]
MASTER = REPO_ROOT / "mocks" / "security_master.json"


def test_tool_schemas_contain_registered_tools() -> None:
    schemas = build_tool_schemas()
    names = {s["function"]["name"] for s in schemas}
    for required in (
        "set_strategy_metadata",
        "inspect_input_file",
        "declare_input_contract",
        "add_node",
        "append_op",
        "set_output",
        "preview",
    ):
        assert required in names
    for s in schemas:
        params = s["function"]["parameters"]
        assert isinstance(params, dict)
        assert params.get("type") == "object" or "type" in params or "properties" in params


def test_agent_dispatches_tool_call(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The mock LLM returns a tool call on the first turn, then a final reply.
    calls: list[dict[str, Any]] = []

    def fake_chat(messages, tools=None, options=None):
        calls.append({"messages": list(messages), "tools_count": len(tools or [])})
        if len(calls) == 1:
            return {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "set_strategy_metadata",
                                "arguments": {
                                    "name": "Mock Strategy",
                                    "notional_value": {"amount": 1000.0, "currency": "USD"},
                                },
                            }
                        }
                    ],
                }
            }
        return {
            "message": {
                "role": "assistant",
                "content": "Recorded the strategy name and notional. What's next?",
            }
        }

    monkeypatch.setattr(agent_loop, "chat", fake_chat)

    session = Session("test-session", tmp_path / "uploads")
    master = JsonFileSecurityMasterAdapter(MASTER)
    result = agent_loop.run(session, master, "Call this 'Mock Strategy' with $1000 USD notional.")

    assert result["error"] is False
    assert "Recorded" in result["text"]
    assert session.builder.name == "Mock Strategy"
    assert session.builder.notional_value.amount == 1000.0
    assert any(t.tool == "set_strategy_metadata" for t in session.trace)
    # Two LLM calls: the tool-emitting turn + the wrap-up turn.
    assert len(calls) == 2
    # The system prompt (and at least the user message) should have been included.
    assert any(m["role"] == "system" for m in calls[0]["messages"])
    assert any(m["role"] == "user" for m in calls[0]["messages"])


def test_agent_handles_llm_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Generic exceptions raised by chat() bubble up to the user as a
    helpful 'something went wrong' message rather than a stack trace."""
    def fake_chat(messages, tools=None, options=None):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(agent_loop, "chat", fake_chat)

    session = Session("test-session", tmp_path / "uploads")
    master = JsonFileSecurityMasterAdapter(MASTER)
    result = agent_loop.run(session, master, "hello")

    assert result["error"] is True
    text = result["text"].lower()
    assert "failed" in text or "unavailable" in text or "couldn't reach" in text
    assert session.messages[-1].role == "agent"


def test_agent_handles_daemon_unreachable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.agent.client import DaemonUnreachable

    def fake_chat(messages, tools=None, options=None):
        raise DaemonUnreachable("Could not reach the Ollama daemon at http://localhost:11434.")

    monkeypatch.setattr(agent_loop, "chat", fake_chat)

    session = Session("test-session", tmp_path / "uploads")
    master = JsonFileSecurityMasterAdapter(MASTER)
    result = agent_loop.run(session, master, "hi")

    assert result["error"] is True
    assert "ollama daemon" in result["text"].lower()


def test_agent_handles_cloud_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.agent.client import CloudUnavailable

    def fake_chat(messages, tools=None, options=None):
        raise CloudUnavailable("Ollama Cloud kept returning 5xx after 3 attempts.")

    monkeypatch.setattr(agent_loop, "chat", fake_chat)

    session = Session("test-session", tmp_path / "uploads")
    master = JsonFileSecurityMasterAdapter(MASTER)
    result = agent_loop.run(session, master, "hi")

    assert result["error"] is True
    assert "ollama cloud" in result["text"].lower()


def test_state_summary_lists_uploads_and_builder(tmp_path: Path) -> None:
    session = Session("s1", tmp_path / "uploads")
    fid = session.register_upload(
        UploadRecord(
            input_id=None,
            original_filename="sample.csv",
            stored_path=tmp_path / "uploads" / "sample.csv",
            headers=["SEDOL", "% Allocation"],
            sample_rows=[{"SEDOL": "ABC", "% Allocation": "1.0"}],
            row_count=50,
        )
    )
    session.builder.set_metadata(name="My Index")

    summary = _build_session_state_summary(session)

    assert "## Uploaded files" in summary
    assert fid in summary
    assert "sample.csv" in summary
    assert "SEDOL" in summary
    assert "rows=50" in summary
    assert "NOT yet bound" in summary
    assert "My Index" in summary


def test_agent_sees_uploads_in_history(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The state-summary system message must be visible to the LLM each turn."""
    captured: list[list[dict[str, Any]]] = []

    def fake_chat(messages, tools=None, options=None):
        captured.append([dict(m) for m in messages])
        return {"message": {"role": "assistant", "content": "ok"}}

    monkeypatch.setattr(agent_loop, "chat", fake_chat)

    session = Session("s1", tmp_path / "uploads")
    session.register_upload(
        UploadRecord(
            input_id=None,
            original_filename="sample.csv",
            stored_path=tmp_path / "uploads" / "sample.csv",
            headers=["SEDOL", "% Allocation"],
            sample_rows=[],
            row_count=10,
        )
    )
    master = JsonFileSecurityMasterAdapter(REPO_ROOT / "mocks" / "security_master.json")
    agent_loop.run(session, master, "what files do I have?")

    assert captured, "chat should have been called"
    msgs = captured[0]
    state_messages = [m for m in msgs if m.get("role") == "system" and "Uploaded files" in m.get("content", "")]
    assert state_messages, "the LLM should see a system message containing the uploads list"
    assert "sample.csv" in state_messages[0]["content"]


def test_agent_handles_invalid_tool_args(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    counter = {"n": 0}

    def fake_chat(messages, tools=None, options=None):
        counter["n"] += 1
        if counter["n"] == 1:
            return {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "add_node",
                                "arguments": {"name": "n", "ops": [{"op": "totally_made_up", "args": {}}]},
                            }
                        }
                    ],
                }
            }
        return {"message": {"role": "assistant", "content": "Sorry, let me try a different op."}}

    monkeypatch.setattr(agent_loop, "chat", fake_chat)
    session = Session("test-session", tmp_path / "uploads")
    master = JsonFileSecurityMasterAdapter(MASTER)
    result = agent_loop.run(session, master, "do something invalid")

    assert result["error"] is False
    # The bad tool call should have produced a tool error (not a Python exception).
    bad_results = [r for r in result["tool_results"] if r["tool"] == "add_node"]
    assert bad_results and bad_results[0]["result"].get("ok") is False
