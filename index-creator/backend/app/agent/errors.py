"""User-friendly error humanization.

The engine, pydantic, and pandas all produce technically-precise but
PM-unfriendly error messages. This module pattern-matches the most common
failure modes and produces a plain-English explanation plus a ``hint`` the
agent can act on. The original technical message is preserved as
``detail`` so developers can still debug.

Every public-facing error path (tool dispatch results, preview results,
HTTP error details) should funnel through ``humanize`` so the PM never
sees a raw stack trace or a pydantic location list.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError


_OP_FIELD_HINT = {
    # known field-name confusions: arg_model -> {wrong_field: right_field}
    "SourceRefArgs": {"ref": "name"},
}


def _value_error_to_friendly(msg: str) -> str | None:
    """Try to translate a pydantic value-error message via the engine
    pattern templates. Returns None if no template matches."""
    # Pydantic prefixes value errors with "Value error, ..." — strip it
    # before pattern matching.
    cleaned = re.sub(r"^Value error,\s*", "", msg)
    for pat, template in _PATTERNS:
        m = pat.search(cleaned)
        if m:
            return template.format(**m.groupdict())
    return None


def _from_pydantic(exc: ValidationError) -> dict[str, str]:
    errs = exc.errors()
    if not errs:
        return {
            "friendly": "The arguments you supplied did not match the expected shape.",
            "hint": "Re-read the tool's argument schema before retrying.",
            "detail": str(exc),
        }

    # Try to detect the ref/name mix-up specifically — it's the most common
    # failure for source.ref tool calls.
    model_name = exc.title or ""
    swap_table = _OP_FIELD_HINT.get(model_name, {})
    field_swaps: list[str] = []
    template_matches: list[str] = []
    other_problems: list[str] = []
    for e in errs:
        loc = ".".join(str(x) for x in e.get("loc", ())) or "(root)"
        msg = e.get("msg", "")
        type_ = e.get("type", "")
        # Combine "extra forbidden 'ref'" + "missing 'name'" into a single hint.
        if type_ == "extra_forbidden" and loc in swap_table:
            field_swaps.append(f"`{loc}` → `{swap_table[loc]}`")
            continue
        if type_ == "missing" and loc in swap_table.values():
            continue  # paired with the extra_forbidden message above
        # Try our friendly pattern templates on value-error messages from
        # custom @model_validator / @field_validator code.
        if type_ == "value_error":
            translated = _value_error_to_friendly(msg)
            if translated:
                template_matches.append(translated)
                continue
        other_problems.append(f"`{loc}`: {msg}")

    parts: list[str] = []
    if field_swaps:
        parts.append(
            "Tool argument used the wrong field name(s): " + ", ".join(field_swaps) + "."
        )
    parts.extend(template_matches)
    if other_problems:
        parts.append("Other validation problems: " + "; ".join(other_problems) + ".")

    friendly = " ".join(parts) if parts else "The tool arguments are not valid."
    hint = (
        "Use exactly the field names listed in the tool's argument schema and re-run the call."
    )
    return {"friendly": friendly, "hint": hint, "detail": str(exc)}


_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # resolve_master / select / column-missing patterns
    (
        re.compile(r"resolve_master\(on=(?P<col>[^)]+)\):.*not present.*have:\s*(?P<have>\[.*\])"),
        "The pipeline tried to resolve the security master using column {col}, but the "
        "current step's DataFrame only has {have}. Add an earlier step that produces a {col} "
        "column (e.g. mark the identifier column with the right identifier_type), or pick a "
        "different identifier in the resolve step.",
    ),
    (
        re.compile(r"select: unknown column\(s\) \[(?P<cols>[^\]]+)\]"),
        "A `select` step asked for column(s) {cols} that don't exist at that point in the "
        "pipeline. Either add them earlier or remove them from the select.",
    ),
    (
        re.compile(r"compute: no current DataFrame"),
        "A compute step ran with no DataFrame loaded yet. Make sure a `source.input` (or "
        "`source.master` / `source.ref`) is the first op in the node.",
    ),
    (
        re.compile(r"normalize: column (?P<col>'[^']+') sums to zero"),
        "Tried to normalize {col} but the values sum to zero. Check whether the upstream "
        "step actually produced numeric values.",
    ),
    (
        re.compile(r"difference\(on=(?P<col>'[^']+')\): column not in DataFrame"),
        "The exclusion step compared on {col}, but that column isn't present yet. The most "
        "common cause is the exclusion file producing a different identifier (e.g. `sedol`) "
        "than the main pipeline (e.g. `ticker`). Make both sides resolve to the same key.",
    ),
    (
        re.compile(r"required column '(?P<col>[^']+)' missing from the uploaded file"),
        "The strategy expects a column named {col} in the uploaded file, but it isn't there. "
        "Check the input contract's `source_name` for that column and the uploaded file's "
        "columns; they need to match.",
    ),
    (
        re.compile(
            r"column '(?P<col>[^']+)' \(semantic=(?P<sem>[^,]+),\s*data_type=(?P<dt>[^)]+)\) cannot have a transform"
        ),
        "The mapping put a divide-by / multiply-by transform on column {col} "
        "(role={sem}, type={dt}), but transforms only apply to numeric columns. "
        "Drop the transform on that column. Transforms are meant for things like "
        "'this percentage column needs to be /100', not for identifiers or text.",
    ),
    (
        re.compile(r"input contract column '(?P<col>[^']+)': transform is only valid on numeric columns"),
        "Tried to apply a divide-by / multiply-by transform to column {col}, but "
        "that column isn't numeric. Remove the transform, or change its data_type "
        "to 'number' if the column really does hold numbers.",
    ),
    (
        re.compile(
            r"^Index\(\[(?P<cols>[^\]]*)\],\s*dtype='object'\)\s*$",
        ),
        "A column is missing (engine detail: {cols}). For multi-file blends, call resolve_master on each "
        "sleeve using the file's mapped id type (e.g. on=`isin` or on=`sedol`); the master then adds a "
        "stable `identifier` column. Use `union` with on=[`identifier`] or `concat` on=`identifier` — "
        "not `resolve_master(on=`ticker`)` unless the file has a ticker column.",
    ),
    (
        re.compile(r"no input_contract declared with id (?P<id>'[^']+')"),
        "The pipeline references the input {id}, but no contract by that id has been "
        "declared yet. Run `declare_input_contract` for that file first.",
    ),
    (
        re.compile(r"input (?P<id>'[^']+') required but not uploaded"),
        "The strategy needs the input {id}, but no file is bound to it yet. Upload the file "
        "(or bind an existing upload via `declare_input_contract`).",
    ),
    (
        re.compile(r"file_id (?P<id>'[^']+') not found"),
        "The file_id {id} isn't attached to this session. The agent should look up the "
        "actual file_id from the auto-refreshed session-state summary.",
    ),
    (
        re.compile(r"unknown node (?P<n>'[^']+')"),
        "A step references node {n}, which doesn't exist. Either create that node first or "
        "fix the reference.",
    ),
    (
        re.compile(r"`output` references unknown node (?P<n>'[^']+')"),
        "The strategy's output is set to {n}, but no node by that name exists. Use "
        "`set_output` with one of the existing node names.",
    ),
    (
        re.compile(r"`(?P<arg>[^`]+)` field required", re.IGNORECASE),
        "Required argument {arg} was missing. Re-issue the tool call with that field set.",
    ),
]


def _from_string(message: str) -> dict[str, str]:
    for pat, template in _PATTERNS:
        m = pat.search(message)
        if m:
            return {
                "friendly": template.format(**m.groupdict()),
                "hint": "Adjust the strategy or contract as described, then retry.",
                "detail": message,
            }
    # Generic fallback — strip leading op names that confuse PMs.
    cleaned = re.sub(r"^\w+:\s*", "", message).strip()
    return {
        "friendly": cleaned or message,
        "hint": "",
        "detail": message,
    }


def humanize(exc: BaseException | str, *, context: str = "") -> dict[str, Any]:
    """Translate any error into ``{friendly, hint, detail, context}``.

    ``friendly`` is one or two sentences a PM can read. ``hint`` is a
    machine/agent-actionable next step (often empty). ``detail`` keeps the
    raw text for the developer console / logs.
    """
    if isinstance(exc, ValidationError):
        out = _from_pydantic(exc)
    elif isinstance(exc, BaseException):
        out = _from_string(str(exc))
    else:
        out = _from_string(exc)
    if context:
        out["context"] = context
    return out
