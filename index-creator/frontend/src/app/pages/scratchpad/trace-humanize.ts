/**
 * Translate raw tool-call traces and DSL ops into plain English suitable for
 * end-user display. The reasoning tab uses these helpers so the PM never sees
 * tool names like "set_strategy_metadata" or JSON arg blobs.
 */

import { TraceEntry, UploadView } from '../../core/api.service';

/** Turn col_1, col_2 into "the 1st column", "the 2nd column" — no engine jargon. */
function humanizeSyntheticColumnName(sourceName: string): string {
  const m = /^col_(\d+)$/i.exec(sourceName.trim());
  if (!m) return `the "${sourceName}" column`;
  const n = parseInt(m[1], 10);
  const ord =
    n === 1
      ? '1st'
      : n === 2
        ? '2nd'
        : n === 3
          ? '3rd'
          : `${n}th`;
  return `the ${ord} column`;
}

/** Column names that appear inside DAG ops (after contract), for display only. */
function humanizeDslColumnName(name: string): string {
  const n = name.trim().toLowerCase();
  if (n === 'raw_weight') return "each line's size values (e.g. market value)";
  if (n === 'weight') return 'index weight';
  if (n === 'quantity') return 'quantity';
  return name;
}

/** Map engine semantic roles to plain language for the Reasoning tab (not the LLM). */
function describeSemanticForUser(semantic: string, identifierType?: string): string {
  const t = (identifierType || '').toLowerCase();
  switch (semantic) {
    case 'security_identifier':
      if (t === 'isin') return 'use as the ISIN for each line';
      if (t === 'sedol') return 'use as the SEDOL for each line';
      if (t === 'cusip') return 'use as the CUSIP for each line';
      if (t === 'ticker') return 'use as the ticker for each line';
      if (t === 'name') return 'use as the security name for each line';
      return 'use as the security identifier for each line';
    case 'raw_weight':
      return 'use these numbers to size each line in the index (we turn them into weights that add to 100%)';
    case 'weight':
      return 'treat as index weights already in decimal form (e.g. 0.05 = 5%)';
    case 'quantity':
      return 'use as share quantities where provided';
    case 'sector':
      return 'sector (if used in the strategy)';
    case 'country':
      return 'country (if used in the strategy)';
    case 'currency':
      return 'currency (if used in the strategy)';
    case 'exclusion_reason':
      return 'reason for exclusion (if applicable)';
    case 'notes':
      return 'notes (if used)';
    default:
      return semantic;
  }
}

interface OpLike {
  op?: string;
  args?: Record<string, unknown> | undefined;
  label?: string;
}

export function humanizeOp(op: OpLike | unknown): string {
  if (!op || typeof op !== 'object') return 'unknown step';
  const o = op as OpLike;
  const args = (o.args ?? {}) as Record<string, any>;

  switch (o.op) {
    case 'source.master':
      return 'Start from the full security master';
    case 'source.input':
      return `Load the uploaded file (${args['input_id'] ?? 'unknown input'})`;
    case 'source.index':
      return `Start from the existing index "${args['name'] ?? '?'}"`;
    case 'source.ref':
      return `Start from the previously-built node "${args['name'] ?? '?'}"`;
    case 'resolve_master': {
      const on = args['on'] ? ` (matching by ${args['on']})` : '';
      return `Attach security-master fields like name, sector, price, currency${on}`;
    }
    case 'select':
      return `Keep only these columns: ${(args['columns'] ?? []).join(', ')}`;
    case 'filter':
      return `Keep only rows where ${args['where'] ?? ''}`;
    case 'compute':
      return `Compute "${humanizeDslColumnName(String(args['column'] ?? ''))}" as ${args['expression']}`;
    case 'sort':
      return `Sort by ${(args['by'] ?? []).join(', ')}${args['descending'] ? ' (descending)' : ''}`;
    case 'top_n':
      return `Take the top ${args['n'] ?? '?'} by ${(args['by'] ?? []).join(', ') || '?'}`;
    case 'bottom_n':
      return `Take the bottom ${args['n'] ?? '?'} by ${(args['by'] ?? []).join(', ') || '?'}`;
    case 'normalize': {
      const part = args['partition_by']?.length
        ? ` within each ${args['partition_by'].join(' / ')}`
        : '';
      return `Rescale ${humanizeDslColumnName(String(args['column'] ?? ''))} so the values sum to 1${part}`;
    }
    case 'rename':
      return `Rename columns: ${Object.entries(args['mapping'] ?? {})
        .map(([k, v]) => `${k} → ${v}`)
        .join(', ')}`;
    case 'difference': {
      const refs = (args['subtract'] ?? [])
        .map((s: any) => s?.ref || 'inline pipeline')
        .join(', ');
      const policy =
        args['on_violation'] === 'fail'
          ? 'fail if any row overlaps'
          : args['on_violation'] === 'warn'
            ? 'warn on overlap'
            : 'silently remove overlaps';
      return `Subtract rows that also appear in ${refs} (matched on ${args['on']}; ${policy})`;
    }
    case 'union':
      return `Combine with ${(args['others'] ?? []).length} other set(s)`;
    case 'concat': {
      const srcs = (args['sources'] ?? []) as Array<{ ref?: string; weight_scale?: number }>;
      const bits = srcs
        .map((s) => (s.ref ? `${s.ref}${s.weight_scale != null ? ` × ${s.weight_scale}` : ''}` : '?'))
        .join(', ');
      const on = args['on'] ?? 'identifier';
      const wc = args['weight_column'] ?? 'weight';
      return `Blend sleeves [${bits}] on ${String(on)} (weight column: ${String(wc)})`;
    }
    default:
      return o.label || `Apply ${o.op}`;
  }
}

const TRACE_NOOP_TOOLS = new Set<string>(['inspect_input_file']);

export interface HumanTrace {
  text: string;
  tone: 'success' | 'info' | 'error';
  timestamp: string;
}

function fmtMoney(amount: number, currency: string): string {
  if (Math.abs(amount) >= 1_000_000) {
    return `${(amount / 1_000_000).toLocaleString(undefined, { maximumFractionDigits: 2 })}M ${currency}`;
  }
  return `${amount.toLocaleString()} ${currency}`;
}

function uploadFilename(uploads: UploadView[], fileId: string | undefined): string {
  if (!fileId) return 'an uploaded file';
  const u = uploads.find((x) => x.file_id === fileId);
  return u ? `"${u.filename}"` : 'an uploaded file';
}

export function humanizeTrace(entry: TraceEntry, uploads: UploadView[]): HumanTrace | null {
  if (entry.error) {
    return {
      text: `Tried "${entry.tool}" but it failed: ${entry.error}`,
      tone: 'error',
      timestamp: entry.timestamp,
    };
  }

  const args = (entry.arguments ?? {}) as Record<string, any>;
  const result = (entry.result_summary ?? {}) as Record<string, any>;

  switch (entry.tool) {
    case 'set_strategy_metadata': {
      const parts: string[] = [];
      if (args['name']) parts.push(`named the strategy "${args['name']}"`);
      if (args['notional_value']) {
        const nv = args['notional_value'];
        parts.push(`set the target notional to ${fmtMoney(nv.amount, nv.currency)}`);
      }
      if (args['asset_class']) parts.push(`asset class: ${args['asset_class']}`);
      if (args['price_as_of']) parts.push(`pricing as of ${args['price_as_of']}`);
      if (parts.length === 0) return null;
      return { text: 'I ' + parts.join(' and ') + '.', tone: 'success', timestamp: entry.timestamp };
    }

    case 'inspect_input_file':
      return {
        text: `Looked at the columns and a few sample rows of ${uploadFilename(uploads, args['file_id'])}.`,
        tone: 'info',
        timestamp: entry.timestamp,
      };

    case 'declare_input_contract': {
      interface ColSpec {
        source_name: string;
        semantic: string;
        identifier_type?: string;
        transform?: { op: string; value: number };
      }
      const cols = (args['columns'] ?? []) as ColSpec[];
      const mappings = cols
        .filter((c) => c.semantic !== 'ignore')
        .map((c) => {
          const colLabel = humanizeSyntheticColumnName(c.source_name);
          const role = describeSemanticForUser(c.semantic, c.identifier_type);
          const tx =
            c.transform?.op === 'divide_by'
              ? ` (treating whole-number percents, ÷${c.transform.value} before use)`
              : '';
          return `${colLabel}: ${role}${tx}`;
        });
      const file = uploadFilename(uploads, args['file_id']);
      const inputLabel = (args['input_id'] as string) || 'this input';
      return {
        text: `For ${file} (as "${inputLabel}"): ${mappings.join(' · ')}.`,
        tone: 'success',
        timestamp: entry.timestamp,
      };
    }

    case 'add_node': {
      const ops = (args['ops'] ?? []) as OpLike[];
      const summary = ops.map((o) => humanizeOp(o)).join(' → ');
      return {
        text: `I built the "${args['name']}" pipeline: ${summary}.`,
        tone: 'success',
        timestamp: entry.timestamp,
      };
    }

    case 'append_op':
      return {
        text: `I added a step to "${args['name']}": ${humanizeOp(args['op'])}.`,
        tone: 'success',
        timestamp: entry.timestamp,
      };

    case 'replace_op':
      return {
        text: `I replaced step #${(args['index'] ?? 0) + 1} of "${args['name']}" with: ${humanizeOp(
          args['op'],
        )}.`,
        tone: 'info',
        timestamp: entry.timestamp,
      };

    case 'remove_op':
      return {
        text: `I removed step #${(args['index'] ?? 0) + 1} from "${args['name']}".`,
        tone: 'info',
        timestamp: entry.timestamp,
      };

    case 'remove_node':
      return { text: `I deleted the "${args['name']}" node.`, tone: 'info', timestamp: entry.timestamp };

    case 'set_output':
      return {
        text: `I marked "${args['name']}" as the index this strategy will produce.`,
        tone: 'success',
        timestamp: entry.timestamp,
      };

    case 'preview': {
      if (result['ok'] === false) {
        return {
          text: `I tried to preview "${args['node'] ?? 'output'}" but ${result['error'] ?? 'the run failed'}.`,
          tone: 'error',
          timestamp: entry.timestamp,
        };
      }
      const node = result['node'] ?? args['node'] ?? 'the index';
      const rows = result['row_count'];
      const wsum = result['weight_sum'];
      const bits = [`previewed "${node}"`];
      if (rows !== undefined) bits.push(`${rows} constituents`);
      if (typeof wsum === 'number') bits.push(`weights sum to ${wsum.toFixed(4)}`);
      return {
        text: 'I ' + bits.join(', ') + '.',
        tone: 'success',
        timestamp: entry.timestamp,
      };
    }

    case 'undo_last':
      return { text: 'I undid the previous change.', tone: 'info', timestamp: entry.timestamp };

    default:
      if (TRACE_NOOP_TOOLS.has(entry.tool)) return null;
      return {
        text: entry.rationale || `I ran "${entry.tool}".`,
        tone: 'info',
        timestamp: entry.timestamp,
      };
  }
}
