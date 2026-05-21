# Custom Index Creation Application — Requirements

> Status: Draft v0.2 (MVP scope; supersedes v0.1)
> Owner: Equity Indexing Team
> Audience: Engineering, Product, Portfolio Managers

---

## 1. Background & Motivation

The equity indexing team relies on standardised and custom index solutions from external index providers, but clients frequently come with **bespoke, simple-to-medium-complexity requirements** that fall outside what providers offer. Examples observed today:

- Client provides a list of securities and target weights; portfolio managers (PMs) manually derive share quantities for a target NAV.
- Client provides a list and asks for **equal weights**, **cap-weighted**, **sector-neutral**, or other weighting schemes.
- Client wants an existing index minus certain securities or sectors, or minus the top-N constituents of another index.
- Client wants a blend of multiple uploaded lists / existing indices in fixed proportions, each with its own per-source exclusions and weighting.
- Client wants a fundamental- or factor-tilted variant (`weight ∝ revenue`, `weight ∝ market_cap × esg_score^0.5`, etc.).

These are handled today via spreadsheets or one-off code changes. Both are slow, error-prone, and do not scale.

**Vision:** an AI-powered application where PMs author index strategies conversationally in a scratchpad, the agent translates the conversation into a **declarative strategy JSON document**, and a **deterministic engine** executes that JSON to produce the index — with **no code changes per new strategy**. Result: faster time-to-market for new client mandates and a durable, auditable artifact (the JSON) per strategy.

Extreme-complexity strategies (e.g., bespoke optimization solvers, complex risk modelling) remain out of scope and continue to be handled by bespoke development; an escape hatch exists for plugging vetted Python functions into the DSL when truly needed.

---

## 2. Goals & Non-Goals

### Goals (MVP)

- Equity-only support, with the architecture (DSL, engine, adapters) designed so fixed-income primitives can be added later without rework.
- Conversational scratchpad where a PM iteratively defines an index strategy in natural language.
- Durable, declarative strategy JSON saved to a local strategy library and reusable across runs.
- **A generic DSL.** New strategy archetypes are expressed by composing existing primitive operations and expressions — never by adding new step types in engine code.
- Deterministic on-demand execution: pick a saved strategy → upload fresh input files → run → export CSV/Excel.
- Live preview panel during authoring so the PM can sanity-check intermediate results.
- Validation gates before export (weight-sum check, security-master resolution, price availability, restricted-list compliance).

### Non-Goals (MVP)

- Scheduled/automated rebalancing, drift monitoring, corporate-action handling.
- Backtesting strategies over historical data.
- Multi-user collaboration, role-based access, shared strategy library, approval workflow.
- Persisted run history across sessions.
- Hand-editing strategy JSON in the UI (chat-only authoring in MVP).
- Integer-share / lot-rounding strategies (MVP uses fractional quantities).
- Fixed-income-specific primitives (duration targets, credit-quality filters, etc.).
- Strategies of extreme complexity that genuinely require bespoke code (handled outside this tool).

---

## 3. Personas & Workflows

### Primary persona: Equity Portfolio Manager (PM)

A PM who needs to deliver an index that meets a client's specification. They are domain experts but not engineers; they should not have to write code or hand-edit JSON.

### Workflow A — Authoring a new strategy (scratchpad)

1. PM opens the scratchpad and describes the index in natural language (*"Take the MSCI World, exclude all Energy and tobacco, then equal-weight the remainder, target NAV $200M"*).
2. The agent calls **typed tool functions** to incrementally build a strategy DAG (named DataFrames, each built by a linear list of ops).
3. After each mutating tool call the engine recomputes the affected node and returns preview stats; the preview panel renders count, top-N by weight, sector/country breakdown, weight-sum check, and restricted-list violations.
4. PM iterates: refines instructions, asks the agent to undo a step, tries alternative weighting schemes, etc.
5. When satisfied, PM names and saves the strategy. The agent serializes the DAG to a strategy JSON file in the local library. Input contracts (column-to-semantic mappings the agent learned from sample uploads) are saved alongside the DAG.

### Workflow B — Running an existing strategy on demand

1. PM picks a saved strategy from the library.
2. The UI displays the input contracts as labelled file-upload widgets; PM uploads CSV/Excel files matching each contract.
3. PM optionally overrides the default notional value via the chat (*"run this with $500M instead of the saved $200M"*).
4. The deterministic engine validates uploads against contracts, then executes the DAG against the security master, prices, and uploaded inputs. **No LLM is in the loop.**
5. Validation gates run; failures are surfaced in the preview panel for the PM to resolve.
6. On success, PM exports constituents, weights, and quantities as CSV or Excel.

---

## 4. Core Concepts

### Strategy (the saved artifact)

A declarative JSON document describing how to build one index. The document is the **single source of truth** for a strategy and the only thing required at production run time. It is human-readable, diff-able, and version-controllable. **PMs never read or write the JSON directly** — they interact through the chat scratchpad.

### Strategy DSL

A small **D**omain-**S**pecific **L**anguage embedded in the JSON. Two parts:

- A set of **operations** (`source.input`, `compute`, `filter`, `concat`, `cap`, …) that produce or transform DataFrames.
- An **expression language** used inside `compute`, `filter`, `aggregate`, etc. (column references, arithmetic, math functions, aggregations, **window functions**, conditionals, strategy placeholders).

Both are intentionally narrow: no loops, no I/O, no arbitrary Python — by design, so saved strategies are safely re-runnable, auditable, and authorable by an agent.

### Strategy as a DAG of named DataFrames

A strategy's body is a **D**irected **A**cyclic **G**raph: each node is a named DataFrame, built by a linear list of ops, and may reference other named DataFrames. One node is designated as the strategy's `output`.

- For simple linear strategies (single source, sequential transforms), the DAG collapses to **one** named DataFrame containing a flat list of ops — as ergonomic as a recipe.
- For multi-source strategies (blend of N uploaded lists / existing indices, each with its own exclusions and weighting), each source is a named DataFrame; a `concat` op blends them.
- For the rare case where one intermediate is consumed by multiple downstream computations, the named-DataFrame model handles it natively — no code changes, no DSL extensions.

### Input contracts

Each strategy declares the input files it expects. **Inputs can be any shape** the client sends — the agent inspects sample data during authoring and records a **column-to-semantic mapping** per file. The mapping decouples client-specific column names from engine-recognised semantics:

- `security_identifier` (with `identifier_type`: `ticker` / `isin` / `sedol` / `cusip` / `name`)
- `weight`, `quantity`, `raw_weight` (post-`transform` if any)
- `sector`, `country`, `currency` (per-row overrides of master data)
- `exclusion_reason`, `notes`, `ignore`

`transform` clauses on a column handle real-world quirks (`divide_by: 100` for percentages, `divide_by: 10000` for basis points, etc.) — recorded by the agent during authoring.

### Deterministic engine

Pure-Python execution of a strategy JSON. Same JSON + same DB snapshot + same uploaded inputs → identical output, byte-for-byte. The engine is a **DAG executor** plus an **expression evaluator**; both are sandboxed and side-effect-free apart from reading the configured data adapters.

---

## 5. Functional Requirements

### 5.1 Scratchpad (authoring UI)

- Chat panel for natural-language interaction with the agent.
- Reasoning trace visible to the PM (each tool call, its arguments, and a one-line agent rationale), per session.
- Preview panel updated after every mutating tool call:
  - Constituent count.
  - Top-N constituents by weight.
  - Sector and country breakdowns.
  - Weight-sum check (target ~1.0 within tolerance).
  - Restricted-list violations.
- Ability to inspect any intermediate named DataFrame (the engine can render a preview of any node, not just the output).
- Ability to undo the last mutating tool call or roll back to any prior point in the session.
- "Save as strategy" action: prompts for name and description, writes the JSON to the strategy library.

### 5.2 Strategy library

- Local-folder-backed list of saved strategies.
- Operations: list, load (open in run UI), duplicate (clone for further editing in scratchpad), rename, delete.
- No authentication, no sharing across machines (MVP).

### 5.3 Run flow

- Strategy selection.
- Display of the strategy's input contracts as labelled file-upload widgets; per-contract validation messages drawn from the saved column mapping.
- Optional notional override via chat input.
- "Run" button triggers deterministic engine execution.
- Validation gate results shown inline; PM cannot export until all critical validations pass.

### 5.4 Validation gates

- **Weight sum**: total of the output's weight column must be within configurable tolerance (default ±0.01%) of 1.0.
- **Security-master resolution**: every output identifier must resolve in the security master.
- **Price availability**: every output identifier must have a price as of the configured `price_as_of` date.
- **Restricted-list compliance**: zero overlap between the output and any declared restricted list.

### 5.5 Export

- Output workbook contains:
  - **Constituents sheet**: identifier, name, weight, price, currency, quantity (fractional), sector, country (and any extra columns declared in `output_spec`).
  - **Metadata sheet**: strategy name, schema version, run timestamp, notional used, `price_as_of`, list of input files used (filename + row count + checksum), validation results, soft warnings, the agent's reasoning trace from the original authoring session if available.
- Formats supported: CSV (one file per sheet) and Excel (.xlsx, multi-sheet).

---

## 6. The Strategy DSL

This section is the spec for what can appear inside a saved strategy.

### 6.1 Primitive operations

Sources (produce a DataFrame; appear as the first op of a node):

| Op | Args | Output |
|---|---|---|
| `source.master` | — | The full security master, lazy |
| `source.index` | `name`, `as_of` | Constituents of an existing index from the master |
| `source.input` | `input_id` | A PM-uploaded file, after `input_contracts` column-mapping is applied |
| `source.ref` | `name` | The contents of another named node (used as a starting DataFrame for further transforms) |

Pure transforms (DataFrame in → DataFrame out; operate on the previous op's output unless an `input` arg is supplied):

| Op | Args | Effect |
|---|---|---|
| `select` | `columns: [...]` | Project to the listed columns |
| `filter` | `where: <expression>` | Keep rows where `where` is truthy |
| `compute` | `column`, `expression` | Add or replace a column from an expression |
| `aggregate` | `group_by: [...]`, `aggregations: { col: <expression>, ... }` | groupby + agg; output is one row per group |
| `sort` | `by: [...]`, `descending: bool` | Order rows |
| `top_n` / `bottom_n` | `n`, `by`, `ties: keep_all \| keep_first` | Keep top/bottom N |
| `normalize` | `column`, `partition_by?` | column ← column / sum(column), optionally per partition |
| `cap` | `column`, `max`, `redistribute: proportional \| uniform \| none`, `partition_by?` | Cap a column at `max`; redistribute excess to remainder |
| `resolve_master` | `on` (`ticker` / `isin` / `sedol` / `cusip`) | Convenience: left-join with `source.master` to attach master fields |
| `rename` | `mapping: { old: new, ... }` | Rename columns |

Multi-DataFrame operations (take one or more `ref`s or inline pipelines as args):

| Op | Args | Effect |
|---|---|---|
| `join` | `right`, `on`, `how`, `suffixes?` | Generic relational join |
| `union` | `others: [...]`, `on?` | Row-wise union; deduplicate on `on` if given |
| `intersect` | `others: [...]`, `on` | Identifier-set intersection |
| `difference` | `subtract: [...]`, `on` | Identifier-set difference (this minus others) |
| `concat` | `sources: [{ ref \| pipeline, weight_scale? }]`, `on`, `combine: weighted_sum \| max \| first \| error`, `on_overlap` | Outer-join + blend across multiple DataFrames; the workhorse for multi-source strategies |

Escape hatch:

| Op | Args | Effect |
|---|---|---|
| `udf` | `name`, `inputs: [...]`, `args` | Call a registered, audited Python function. Adding a UDF is a one-time framework change, not per-strategy. |

That is the complete primitive set for MVP. Adding a new strategy archetype = composing these in a new DAG, no engine code changes.

### 6.2 Expression language

Used inside `filter.where`, `compute.expression`, `aggregate.aggregations`, `cap` thresholds, etc. Sandboxed tree-walking interpreter — no Python `eval`.

| Construct | Examples |
|---|---|
| Literals | `1.0`, `"Energy"`, `true`, `null` |
| Column references | `weight`, `market_cap_usd`, `sector` |
| Arithmetic | `+ - * / **`, unary `-` |
| Comparison / logical | `< > <= >= = != and or not` |
| Membership | `sector in ["Tech","Health Care"]`, `ticker not in [...]` |
| Math functions | `abs`, `log`, `exp`, `sqrt`, `pow`, `min`, `max`, `round`, `clip`, `sign` |
| Aggregations | `sum(...)`, `mean(...)`, `median(...)`, `std(...)`, `count_rows()`, `n_distinct(...)`, `percentile(col, p)` |
| Window functions | `sum(market_cap_usd) over (partition by sector)`, `rank(market_cap_usd descending)`, `rank_pct(returns_12m)` |
| Conditionals | `if rank_pct(returns_12m) >= 0.8 then 1.5 else if rank_pct(returns_12m) <= 0.2 then 0.7 else 1.0` |
| FX/price helpers | `price_in("USD")`, `convert(amount, "EUR", "USD")` |
| Strategy placeholders | `$notional.amount`, `$notional.currency`, `$price_as_of`, `$asset_class` |

The expression language is intentionally similar in shape to SQL window expressions / pandas eval — familiar to engineers, easy for the LLM to author, and amenable to static type-checking against the current DataFrame's column set.

### 6.3 What this DSL gives us

Sample of strategy archetypes, each expressed as a different composition of the same primitives. **Zero engine changes between any of these.**

| Archetype | Defining op / expression |
|---|---|
| Equal-weight from a client list | `compute weight = 1.0 / count_rows()` |
| Use client-provided weights | `compute weight = raw_weight / sum(raw_weight)` |
| Cap-weighted | `compute weight = market_cap_usd / sum(market_cap_usd)` |
| Square-root cap-weighted | `compute weight = pow(market_cap_usd, 0.5) / sum(pow(market_cap_usd, 0.5))` |
| Fundamental-weighted (revenue) | `compute weight = revenue / sum(revenue)` |
| Sector-neutral, cap-weighted within sector | `compute weight = (1.0 / n_distinct(sector)) * (market_cap_usd / sum(market_cap_usd) over (partition by sector))` |
| 5% single-name cap with redistribution | `cap column=weight, max=0.05, redistribute=proportional` |
| ESG-tilted | `compute weight = market_cap_usd * pow(esg_score, 0.5) / sum(market_cap_usd * pow(esg_score, 0.5))` |
| Inverse-volatility | `compute weight = (1.0 / volatility) / sum(1.0 / volatility)` |
| Momentum-tilted top/bottom quintile | conditional expression on `rank_pct` plus a renormalize |
| Index A minus top-N of Index B | two `source.index` nodes; `top_n` then `difference` |
| 4-source 25/25/25/25 blend | one `concat` op over four named sub-pipelines |
| Restricted-list aware | `difference` against `source.input("restricted_list")` |
| Conditional inclusion (e.g., ADV > $1M) | `filter where adv_30d * price_in("USD") > 1000000` |
| Sector cap (no sector >25%) | `cap column=weight, max=0.25, partition_by=sector, redistribute=proportional` |

---

## 7. Strategy JSON Shape

```json
{
  "schema_version": "2.0",
  "name": "Client A Custom Weights Index",
  "description": "...",
  "summary": "...",
  "asset_class": "equity",
  "notional_value": { "amount": 100000000, "currency": "USD" },
  "price_as_of": "latest",

  "input_contracts": [
    {
      "id": "<input_id>",
      "label": "...",
      "description": "...",
      "required": true,
      "format_hints": ["csv", "xlsx"],
      "columns": [
        {
          "source_name": "<column header in client's file>",
          "semantic": "security_identifier" | "weight" | "raw_weight" | "quantity" | "sector" | "country" | "currency" | "exclusion_reason" | "ignore",
          "identifier_type": "ticker" | "isin" | "sedol" | "cusip" | "name",
          "data_type": "string" | "number" | "boolean",
          "required": true,
          "transform": { "op": "divide_by", "value": 100, "reason": "..." }
        }
      ]
    }
  ],

  "nodes": {
    "<node_name>": [
      { "op": "<op_name>", "args": { ... }, "label": "(optional)" },
      ...
    ]
  },
  "output": "<node_name>",

  "validations": {
    "weight_sum_tolerance": 0.0001,
    "require_security_master_resolution": true,
    "require_price_available": true,
    "fail_on_restricted_list_overlap": true
  },

  "output_spec": {
    "columns": ["identifier", "ticker", "name", "weight", "price", "currency", "quantity", "sector", "country"],
    "formats": ["csv", "xlsx"],
    "metadata_sheet": true
  }
}
```

Notes:

- `nodes` is a map from name → linear list of ops. The first op of a node is typically a source (`source.input`, `source.index`, `source.master`, `source.ref`).
- An op normally consumes the previous op's output. Where an op needs an additional DataFrame (e.g., `concat.sources`, `difference.subtract`, `join.right`), it can be supplied as `{ "ref": "<node_name>" }` or as an inline pipeline (a list of ops).
- `output` names the node whose final state is exported.
- Strategy-level placeholders (`$notional.amount`, `$price_as_of`, etc.) used inside expressions are resolved at run time; chat-based per-run overrides mutate the top-level value, not the steps.

Worked examples live alongside this document under `strategies/`:

- `strategies/custom_weights_example.json` — single-source, client-provided weights, optional restricted list.
- `strategies/equal_weight_example.json` — single-source, equal weighting from an uploaded ticker list.

---

## 8. Engine Execution Model

When a saved strategy is run, the engine executes the following phases. **No LLM is in this path.**

### Phase A — Validate uploads against `input_contracts`

For each input contract whose `id` was referenced by a `source.input` op:

- Confirm the uploaded file exists and parses.
- Confirm every required column (by `source_name`) is present with the declared `data_type`.
- Apply column transforms (e.g., `divide_by: 100`).
- Drop columns whose `semantic` is `ignore`.
- Produce an in-memory normalized DataFrame for that input.

### Phase B — Identifier resolution

Wherever the DSL touches the security master (`source.master`, `source.index`, `resolve_master`), the engine resolves identifiers against the configured `SecurityMasterAdapter`. Master fields (`name`, `sector`, `country`, `currency`, `price`, `market_cap_usd`, `shares_outstanding`, `esg_score`, `adv_30d`, …) are attached. Unresolved identifiers are surfaced as structured errors.

### Phase C — Execute the DAG

The engine performs a topological sort of `nodes` (using `source.ref` and inline `ref` references as edges) and computes each node bottom-up. Within a node, ops execute in list order; each op is a pure function `(df_in, args, adapters) → df_out`. Each op type maps to one well-defined engine function — see the table in §6.1.

The engine caches the result of each named node in memory for the duration of the run, so a node referenced by multiple consumers is computed exactly once.

### Phase D — Validation gates

After the `output` node has been computed:

- **Weight sum**: `Σ weight` must be within `validations.weight_sum_tolerance` of 1.0.
- **Security-master resolution**: every row in the output must have resolved master fields.
- **Price availability**: every row must have a non-null price as of `price_as_of`.
- **Restricted-list compliance**: any `source.input` whose contract semantic suggests a restricted list (or any explicit policy-flagged list) is checked for overlap with the output.

Any failed gate blocks export and surfaces a structured error in the run UI. Soft warnings (e.g., stale prices > 7 days) are surfaced but do not block.

### Phase E — Export per `output_spec`

Project the output to the listed columns; write CSV (one file per sheet) or Excel (multi-sheet) with a metadata sheet describing the run.

---

## 9. Authoring Pipeline

This is how a strategy JSON is **produced** from a natural-language conversation. PMs never see this layer; it is the contract between the chat UI, the LLM agent, and the engine.

### 9.1 Actors

```mermaid
flowchart LR
    PM[Portfolio Manager] -- chat + file uploads --> UI[Frontend]
    UI -- HTTP/WebSocket --> Session[Backend session state]
    Session -- contains --> Builder[StrategyBuilder<br/>in-memory DAG]
    Session -- conversation --> Agent[LLM Agent<br/>tool/function calling]
    Agent -- typed tool calls --> Tools[Tool layer]
    Tools -- mutate --> Builder
    Tools -- call --> Engine[Deterministic engine]
    Engine -- read --> Master[(Security master)]
    Engine -- read --> Uploads[Per-session file store]
    Engine -- preview stats --> Tools
    Tools -- result + preview --> Agent
    Agent -- explanation --> UI
    Builder -- on save --> Serializer[JSON serializer]
    Serializer --> File[strategies/<name>.json]
```

The agent never writes JSON directly. It calls typed tool functions; each call mutates an in-memory `StrategyBuilder` (the working DAG plus metadata and learned input contracts). The serializer turns the builder into the JSON document on save.

### 9.2 The agent's tool catalog

Exposed to the LLM via the function-calling API, with `pydantic` argument schemas auto-published as JSON Schema function definitions.

| Category | Tool | Mutates builder? | Calls engine? |
|---|---|---|---|
| File handling | `inspect_input_file(file_id)` | No (returns headers + sample rows) | No |
| File handling | `declare_input_contract(id, label, columns[])` | Yes | No |
| DAG editing | `add_node(name, ops[])` | Yes | Yes (executes the new node) |
| DAG editing | `append_to_node(name, op)` | Yes | Yes (re-executes the node from scratch and any downstream consumers) |
| DAG editing | `replace_op(node, index, op)` / `remove_op(node, index)` | Yes | Yes |
| DAG editing | `remove_node(name)` | Yes | Yes (cascades through `ref`s) |
| DAG editing | `set_output(name)` | Yes | No |
| Metadata | `set_strategy_metadata(name?, description?, notional?, price_as_of?, asset_class?)` | Yes | No |
| Inspection | `preview(node?, top_n?, group_by?)` | No | Yes (non-mutating) |
| Inspection | `describe_state()` | No | No (summarises builder) |
| Editing | `undo_last()` / `rollback_to(checkpoint_id)` | Yes | Yes |
| Persistence | `save_strategy(name)` / `load_strategy(name)` | No / Yes | No / Yes |

The system prompt teaches the agent (a) the primitive ops + expression language, (b) a small library of *recipes* (equal-weight, cap-weight, sector-neutral, etc.) — recipes are inline guidance for the LLM, not engine code; they expand to primitive ops when the agent emits tool calls. The saved JSON always shows the expanded primitives.

### 9.3 How the column-to-semantic mapping is inferred

When `inspect_input_file` runs, the backend reads only the header row + first 5 data rows (capped). The agent uses these to propose a mapping based on header lexical hints, sample-value shape, and prior chat context. The proposal is **always surfaced in chat for PM confirmation** before `declare_input_contract` is invoked. PM corrections are applied before the contract is recorded.

### 9.4 Save

`save_strategy` runs builder → `pydantic` model → JSON Schema-validated output → file. The agent also generates a one-paragraph `summary` field at save time so reviewers can read what a strategy does without ever seeing the JSON.

---

## 10. Architecture & Tech Stack

```mermaid
flowchart LR
    PM[Portfolio Manager] -->|NL chat| Agent[LLM Agent]
    Agent -->|typed tool calls| Engine[Deterministic Engine]
    DB[(Security Master + Prices DB)] --> Engine
    Files[CSV/Excel uploads] --> Engine
    Engine -->|preview stats| Agent
    Agent -->|explanation + preview| PM
    Engine -->|serialize| JSON[Strategy JSON]
    JSON -->|saved to local folder| Repo[(Strategy Library)]
    Repo -->|on-demand run, no LLM| Engine2[Deterministic Engine]
    UploadsAtRun[New CSV/Excel uploads] --> Engine2
    Engine2 --> Output[CSV / Excel export]
```

### Backend

- **Language**: Python 3.11+.
- **Web framework**: FastAPI.
- **Schema/validation**: `pydantic` v2 for the strategy JSON, input contracts, op-argument schemas, and tool-argument schemas.
- **Compute**: `pandas` (or `polars` if performance dictates) and `numpy` for DataFrame ops.
- **Expression evaluator**: a small AST-based interpreter implementing §6.2 (no Python `eval`); supports column references, arithmetic, comparisons, math/aggregation/window functions, conditionals, and strategy placeholders.
- **DAG executor**: topological sort over `nodes`, in-memory caching of named node results per run.
- **Workbook export**: `openpyxl` for `.xlsx`; built-in `csv` for CSV.
- **LLM client**: configurable via environment; primary target is Azure OpenAI or an internal corporate LLM gateway. The agent uses tool/function calling (no free-form code generation).

### Frontend

- **Framework**: React + TypeScript.
- **Styling/components**: Tailwind CSS + a clean component library (TBD; shadcn/ui suggested).
- **Layout**: split-pane scratchpad — chat on one side, preview panel (tables, charts, validations) on the other; ability to inspect any named node's preview.

### Data adapters (pluggable)

- `SecurityMasterAdapter` — read-only interface for constituent metadata and existing index constituent lists.
- `PriceAdapter` — read-only interface for prices on a given `as_of` date.
- A real DB-backed implementation **and** a local-JSON implementation (`mocks/security_master.json`) for development and POC. Both implement the same interface.

### Storage

- Strategy library: local filesystem folder (configurable path), one JSON file per strategy.
- Per-run uploads: per-session temp folder; cleaned on session end (no persisted run history in MVP).

### Deployment

- Single-user local app for MVP.

---

## 11. Extensibility Considerations

The MVP is equity-only, but the design is structured so additions are configuration-only or rare framework-level changes:

- **Asset-class-tagged DSL.** The `asset_class` field routes to asset-class-specific validations and adapters; equity strategies remain unaffected when fixed-income support is added.
- **Adapter interfaces.** The engine never talks to a specific database; new asset classes can introduce additional adapter interfaces (e.g., `YieldCurveAdapter`) without touching existing code.
- **Generic primitive set.** New strategy archetypes are expressed as new compositions of the same primitives — **no engine changes**. Sector-neutral, cap-weighted, factor-tilted, multi-source blend, restricted-list aware: all are different JSON, same engine.
- **Expression language.** Adding new math/aggregation functions is a one-line addition to the evaluator's function table — non-breaking.
- **UDF escape hatch.** Strategies that genuinely require bespoke logic (e.g., a custom optimizer) call a registered UDF via the `udf` op. Adding a UDF is a one-time framework change reusable across many strategies.
- **Versioned schema.** `schema_version` enables forward-compatible migrations as the DSL evolves.
- **Pure ops.** Every op is pure with respect to its declared inputs, so caching, parallel evaluation, and partial recompute are straightforward.

---

## 12. Validations, Errors & In-Session Audit

- **Validation gates** (see §5.4 and §8 Phase D) run automatically before export; failures block export.
- **Soft warnings** (e.g., stale prices, weights renormalized due to slight drift) are surfaced but do not block.
- **Static checks at save time.** Before a strategy is saved, the JSON is validated against the DSL schema; expressions are statically checked against the inferred column set of their input DataFrames so dangling column references fail at save, not run.
- **Agent reasoning trace** is shown in the chat for the current session — every tool call, its arguments, and a one-line agent rationale. The trace is not persisted across runs in MVP; future versions will persist it as part of run history.
- **Engine errors** (missing input, schema mismatch, expression type error, security not in master, no price for `as_of`) produce structured errors with the offending row/identifier/expression for fast diagnosis.

---

## 13. Out of Scope for MVP / Future Roadmap

- **Lifecycle**: scheduled rebalancing, drift monitoring, corporate-action handling, dividend reinvestment.
- **Analytics**: backtesting; risk/factor decomposition of the resulting index.
- **Authoring**: hand-editing strategy JSON in the UI; visual graph editor of the DAG.
- **Collaboration**: multi-user support, shared library, role-based access, approval workflow, audit DB.
- **Run management**: persisted run history; integer-share / lot-rounding strategies.
- **Asset classes**: fixed-income-specific primitives such as duration-targeted weighting, credit-quality filters, key-rate-duration matching.
- **Extreme complexity strategies**: continue to be handled by bespoke development outside this tool, plugged in via the `udf` escape hatch when integration is desired.

---

## 14. Open Questions

- Exact LLM provider and the corporate gateway's tool-calling API surface.
- Schema and connection details for the security-master and prices DB (column names, identifier conventions, point-in-time semantics).
- Price granularity required: end-of-day only, or intraday/snap-times?
- Final choice of frontend component library.
- Tolerance defaults for weight-sum and stale-price warnings.
- Behaviour when an uploaded list contains identifiers not present in the security master (hard fail vs. warn-and-skip — current default: hard fail at validation gate).
- Choice of underlying DataFrame library (pandas vs. polars) — drives expression-evaluator design.
- Initial set of UDFs (if any) registered for the POC.
