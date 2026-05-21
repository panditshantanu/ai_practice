"""End-to-end test of the session API: create, upload, build a strategy via
tool calls, preview, save."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.deps import reset_for_tests
from app.main import create_app
from app.settings import get_settings


REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("STRATEGIES_DIR", str(tmp_path / "strategies"))
    monkeypatch.setenv("SESSION_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("SECURITY_MASTER_PATH", str(REPO_ROOT / "mocks" / "security_master.json"))
    # Reset cached singletons so they pick up the patched env vars.
    import app.settings

    app.settings._settings = None
    reset_for_tests()
    return TestClient(create_app())


def _tool(client: TestClient, sid: str, name: str, args: dict) -> dict:
    r = client.post(f"/sessions/{sid}/tools/{name}", json=args)
    assert r.status_code == 200, r.text
    return r.json()


def test_full_authoring_flow(client: TestClient) -> None:
    # 1. Create a session.
    r = client.post("/sessions")
    assert r.status_code == 200
    sid = r.json()["session_id"]

    # 2. Upload the client weights file. Backend returns synthetic column
    # names (col_1, col_2, ...) and a sniffer-based header hint.
    with (FIXTURES / "client_weights.csv").open("rb") as f:
        r = client.post(
            f"/sessions/{sid}/uploads",
            files={"file": ("client_weights.csv", f, "text/csv")},
        )
    assert r.status_code == 200, r.text
    upload = r.json()
    assert upload["headers"] == ["col_1", "col_2", "col_3"]
    assert upload["row_count"] == 11  # 10 data rows + 1 header row, all read as data
    assert upload["original_first_row"] == ["Security", "% Allocation", "Notes"]
    assert upload["header_likely"] is True
    file_id = upload["file_id"]

    # 3. Declare an input contract bound to that upload.
    _tool(
        client,
        sid,
        "declare_input_contract",
        {
            "file_id": file_id,
            "input_id": "client_weights",
            "label": "Client weights file",
            "description": "Uploaded list of tickers and target weights.",
            "required": True,
            "skip_rows": 1,
            "columns": [
                {
                    "source_name": "col_1",
                    "semantic": "security_identifier",
                    "identifier_type": "ticker",
                    "data_type": "string",
                    "required": True,
                },
                {
                    "source_name": "col_2",
                    "semantic": "raw_weight",
                    "data_type": "number",
                    "required": True,
                    "transform": {
                        "op": "divide_by",
                        "value": 100,
                        "reason": "Client expresses allocations as percentages.",
                    },
                },
                {
                    "source_name": "col_3",
                    "semantic": "ignore",
                    "data_type": "string",
                    "required": False,
                },
            ],
        },
    )

    # 4. Set strategy-level metadata.
    _tool(
        client,
        sid,
        "set_strategy_metadata",
        {
            "name": "Client A Custom Weights",
            "description": "Use client-supplied weights as-is.",
            "summary": "Normalize client weights and derive share quantities.",
            "asset_class": "equity",
            "notional_value": {"amount": 100_000_000, "currency": "USD"},
        },
    )

    # 5. Add the index node with the full op pipeline.
    _tool(
        client,
        sid,
        "add_node",
        {
            "name": "index",
            "ops": [
                {"op": "source.input", "args": {"input_id": "client_weights"}},
                {"op": "resolve_master", "args": {"on": "ticker"}},
                {"op": "compute", "args": {"column": "weight", "expression": "raw_weight / sum(raw_weight)"}},
                {
                    "op": "compute",
                    "args": {
                        "column": "quantity",
                        "expression": "(weight * $notional.amount) / price_in($notional.currency)",
                    },
                },
            ],
        },
    )
    _tool(client, sid, "set_output", {"name": "index"})

    # 6. Preview the output. Should show 10 rows summing to weight 1.0.
    r = client.get(f"/sessions/{sid}/preview")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["row_count"] == 10
    assert body["weight_sum"] == pytest.approx(1.0, abs=1e-6)
    assert "preview_rows" in body and len(body["preview_rows"]) > 0

    # 7. Save the strategy. File should land in the patched STRATEGIES_DIR.
    r = client.post(f"/sessions/{sid}/save", json={})
    assert r.status_code == 200, r.text
    saved = r.json()
    saved_path = Path(saved["path"])
    assert saved_path.exists()
    payload = json.loads(saved_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "2.0"
    assert payload["output"] == "index"
    assert payload["name"] == "Client A Custom Weights"
    assert any(c["id"] == "client_weights" for c in payload["input_contracts"])


def test_save_refuses_incomplete_strategy(client: TestClient) -> None:
    sid = client.post("/sessions").json()["session_id"]
    r = client.post(f"/sessions/{sid}/save", json={"name": "Half-baked"})
    assert r.status_code == 400


def test_unknown_tool_404(client: TestClient) -> None:
    sid = client.post("/sessions").json()["session_id"]
    r = client.post(f"/sessions/{sid}/tools/nope", json={})
    assert r.status_code == 404


def test_tool_meta_endpoint_lists_tools(client: TestClient) -> None:
    r = client.get("/sessions/_meta/tools")
    assert r.status_code == 200
    names = {t["name"] for t in r.json()}
    for required in ("set_strategy_metadata", "declare_input_contract", "add_node", "preview", "undo_last"):
        assert required in names


def test_preview_missing_uploads_returns_error(client: TestClient) -> None:
    sid = client.post("/sessions").json()["session_id"]
    _tool(
        client,
        sid,
        "set_strategy_metadata",
        {"name": "x", "notional_value": {"amount": 1.0, "currency": "USD"}},
    )
    _tool(
        client,
        sid,
        "add_node",
        {
            "name": "index",
            "ops": [{"op": "source.input", "args": {"input_id": "client_weights"}}],
        },
    )
    _tool(client, sid, "set_output", {"name": "index"})
    r = client.get(f"/sessions/{sid}/preview")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
