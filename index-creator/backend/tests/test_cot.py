from app.agent.cot import THINKING_END, THINKING_START, split_reply_and_thinking


def test_split_no_thinking() -> None:
    r, t = split_reply_and_thinking("Hello user")
    assert r == "Hello user"
    assert t is None


def test_split_with_thinking() -> None:
    raw = f"""{THINKING_START}
- Plan a
- Plan b
{THINKING_END}
I updated the strategy as discussed."""
    r, t = split_reply_and_thinking(raw)
    assert "Plan a" in (t or "")
    assert "updated the strategy" in r


def test_union_args_accepts_str_on() -> None:
    from app.dsl.ops import UnionArgs

    u = UnionArgs(others=[{"ref": "a"}], on="identifier")
    assert u.on == ["identifier"]


def test_op_concat_merges(tmp_path) -> None:
    from pathlib import Path

    import pandas as pd

    from app.dsl import InputContract, NotionalValue, Op, OutputSpec, Strategy, Validations
    from app.dsl.models import InputColumn
    from app.engine.adapters import InputFileLoader, JsonFileSecurityMasterAdapter
    from app.engine.runner import ExecutionContext, build_placeholders, execute

    master_path = Path(__file__).resolve().parents[2] / "mocks" / "security_master.json"
    master = JsonFileSecurityMasterAdapter(master_path)
    mdf = master.all()
    r0 = mdf.iloc[0]
    r1 = mdf.iloc[1]

    # two tiny headerless CSVs: col_1 isin, col_2 raw_weight
    d1 = tmp_path / "a.csv"
    d1.write_text(f"{r0['isin']},0.4\n", encoding="utf-8")
    d2 = tmp_path / "b.csv"
    d2.write_text(f"{r1['isin']},0.6\n", encoding="utf-8")

    col = InputColumn(
        source_name="col_1",
        semantic="security_identifier",
        identifier_type="isin",
        data_type="string",
    )
    colw = InputColumn(
        source_name="col_2", semantic="raw_weight", data_type="number", required=True
    )
    c1 = InputContract(
        id="a",
        label="A",
        columns=[col, colw],
        skip_rows=0,
    )
    c2 = InputContract(
        id="b",
        label="B",
        columns=[
            col,
            colw,
        ],
        skip_rows=0,
    )
    n1: list[Op] = [
        Op(op="source.input", args={"input_id": "a"}),
        Op(op="resolve_master", args={"on": "isin"}),
        Op(
            op="compute",
            args={
                "column": "weight",
                "expression": "raw_weight / sum(raw_weight) * 0.5",
            },
        ),
    ]
    n2: list[Op] = [
        Op(op="source.input", args={"input_id": "b"}),
        Op(op="resolve_master", args={"on": "isin"}),
        Op(
            op="compute",
            args={"column": "weight", "expression": "raw_weight / sum(raw_weight) * 0.5"},
        ),
    ]
    nblend: list[Op] = [
        Op(
            op="concat",
            args={
                "sources": [{"ref": "n1", "weight_scale": 1.0}, {"ref": "n2", "weight_scale": 1.0}],
                "on": "identifier",
                "weight_column": "weight",
            },
        )
    ]
    strategy = Strategy(
        schema_version="2.0",
        name="t",
        notional_value=NotionalValue(amount=1_000_000, currency="USD"),
        input_contracts=[c1, c2],
        nodes={"n1": n1, "n2": n2, "out": nblend},
        output="out",
        output_spec=OutputSpec(columns=["weight"]),
        validations=Validations(),
    )
    # Register paths for inputs (session-like map)
    ctx = ExecutionContext(
        strategy=strategy,
        master=master,
        inputs=InputFileLoader(
            {
                "a": d1,
                "b": d2,
            }
        ),
        contracts_by_id={c.id: c for c in strategy.input_contracts},
        placeholders=build_placeholders(strategy),
    )
    res = execute(strategy, ctx)
    out = res.get("out")
    assert out is not None
    assert not out.empty
    assert "identifier" in out.columns
    wsum = float(out["weight"].sum())
    assert abs(wsum - 1.0) < 0.0001, wsum
