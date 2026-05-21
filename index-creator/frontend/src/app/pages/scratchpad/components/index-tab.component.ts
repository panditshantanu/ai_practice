import { Component, computed, input, output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ButtonModule } from 'primeng/button';
import { TableModule } from 'primeng/table';
import { TagModule } from 'primeng/tag';
import { ProgressBarModule } from 'primeng/progressbar';
import { TooltipModule } from 'primeng/tooltip';
import { BuilderView, TraceEntry } from '../../../core/api.service';

interface PreviewSummary {
  node: string;
  row_count: number;
  columns: string[];
  preview_rows: Record<string, unknown>[];
  weight_sum?: number;
  sector_breakdown?: Array<{ sector: string | null; weight: number }>;
}

@Component({
  selector: 'ic-index-tab',
  standalone: true,
  imports: [CommonModule, ButtonModule, TableModule, TagModule, ProgressBarModule, TooltipModule],
  template: `
    @if (preview()) {
      <div class="space-y-6">
        <!-- Hero -->
        <div class="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <div class="text-[11px] uppercase tracking-widest text-slate-500">Generated index</div>
            <div class="text-2xl font-semibold mt-0.5 text-slate-100">
              {{ builder().name || 'Untitled strategy' }}
            </div>
            <div class="text-xs text-slate-400 mt-1">
              Output of the
              <code class="text-sky-300">{{ preview()!.node }}</code> node · target notional
              {{ formatMoney(builder().notional_value.amount, builder().notional_value.currency) }}
            </div>
          </div>
          <div class="flex gap-2">
            <p-button
              label="Save strategy"
              icon="pi pi-save"
              size="small"
              [disabled]="!isComplete() || busy()"
              [pTooltip]="
                isComplete()
                  ? 'Save the configuration to strategies/'
                  : 'Strategy is not yet complete: ' + missingReasons().join('; ')
              "
              tooltipPosition="bottom"
              (onClick)="save.emit()"
            ></p-button>
          </div>
        </div>

        <!-- Hero metrics -->
        <div class="grid grid-cols-4 gap-3">
          <div class="rounded-xl bg-gradient-to-br from-sky-900/40 to-slate-800/40 border border-sky-800/40 p-4">
            <div class="text-[11px] uppercase tracking-widest text-sky-300">Constituents</div>
            <div class="text-3xl font-semibold mt-1 tabular-nums">{{ preview()!.row_count }}</div>
            <div class="text-[11px] text-slate-400 mt-0.5">securities in the index</div>
          </div>
          <div
            class="rounded-xl bg-slate-800/40 border p-4"
            [class.border-emerald-700]="weightOk()"
            [class.border-amber-700]="!weightOk() && preview()!.weight_sum !== undefined"
            [class.border-slate-700]="preview()!.weight_sum === undefined"
          >
            <div class="text-[11px] uppercase tracking-widest text-slate-400">Weight sum</div>
            <div
              class="text-3xl font-semibold mt-1 tabular-nums"
              [class.text-emerald-400]="weightOk()"
              [class.text-amber-400]="!weightOk() && preview()!.weight_sum !== undefined"
            >
              @if (preview()!.weight_sum !== undefined) {
                {{ preview()!.weight_sum | number: '1.4-4' }}
              } @else {
                —
              }
            </div>
            <div class="text-[11px] text-slate-400 mt-0.5">
              @if (weightOk()) {
                ✓ normalized to 1.0
              } @else if (preview()!.weight_sum !== undefined) {
                off by {{ weightDelta() | number: '1.4-4' }}
              } @else {
                weight column not present
              }
            </div>
          </div>
          <div class="rounded-xl bg-slate-800/40 border border-slate-700 p-4">
            <div class="text-[11px] uppercase tracking-widest text-slate-400">Realized notional</div>
            <div class="text-3xl font-semibold mt-1 tabular-nums">
              @if (realizedNotional() !== null) {
                {{ realizedShort() }}
              } @else {
                —
              }
            </div>
            <div class="text-[11px] text-slate-400 mt-0.5">
              @if (realizedNotional() !== null) {
                {{ builder().notional_value.currency }} from price × quantity
              } @else {
                run includes prices &amp; quantities
              }
            </div>
          </div>
          <div class="rounded-xl bg-slate-800/40 border border-slate-700 p-4">
            <div class="text-[11px] uppercase tracking-widest text-slate-400">Sectors</div>
            <div class="text-3xl font-semibold mt-1 tabular-nums">
              {{ preview()!.sector_breakdown?.length ?? 0 }}
            </div>
            <div class="text-[11px] text-slate-400 mt-0.5">distinct sectors covered</div>
          </div>
        </div>

        <!-- Constituent table -->
        @if (preview()!.preview_rows && preview()!.preview_rows.length > 0) {
          <div class="rounded-xl border border-slate-800 overflow-hidden">
            <div class="px-4 py-2.5 bg-slate-900/60 border-b border-slate-800 flex items-center gap-2">
              <i class="pi pi-table text-slate-400"></i>
              <div class="text-sm font-medium">Constituents</div>
              <div class="text-xs text-slate-500">
                showing first {{ preview()!.preview_rows.length }} of
                {{ preview()!.row_count }}
              </div>
            </div>
            <p-table
              [value]="preview()!.preview_rows"
              [columns]="visibleColumns()"
              [scrollable]="true"
              scrollHeight="380px"
              styleClass="text-xs"
            >
              <ng-template pTemplate="header" let-cols>
                <tr>
                  @for (c of cols; track c) {
                    <th class="!text-[10px] !font-semibold !uppercase !tracking-wider">
                      {{ prettyHeader(c) }}
                    </th>
                  }
                </tr>
              </ng-template>
              <ng-template pTemplate="body" let-row let-cols="columns">
                <tr>
                  @for (c of cols; track c) {
                    <td
                      class="!text-xs"
                      [class.text-right]="isNumericCol(c)"
                      [class.tabular-nums]="isNumericCol(c)"
                      [class.font-medium]="c === 'ticker' || c === 'identifier'"
                    >
                      {{ cellText(row, c) }}
                    </td>
                  }
                </tr>
              </ng-template>
            </p-table>
          </div>
        }

        <!-- Sector breakdown -->
        @if (preview()!.sector_breakdown && preview()!.sector_breakdown!.length > 0) {
          <div class="rounded-xl border border-slate-800 p-4">
            <div class="flex items-center gap-2 mb-3">
              <i class="pi pi-chart-pie text-slate-400"></i>
              <div class="text-sm font-medium">Sector breakdown</div>
            </div>
            <div class="space-y-1.5">
              @for (s of preview()!.sector_breakdown!; track s.sector) {
                <div class="flex items-center gap-3 text-xs">
                  <div class="w-40 truncate text-slate-300" [title]="s.sector || '(no sector)'">
                    {{ s.sector || '(no sector)' }}
                  </div>
                  <div class="flex-1 h-2 bg-slate-800 rounded-full overflow-hidden">
                    <div
                      class="h-full bg-gradient-to-r from-sky-500 to-sky-400"
                      [style.width.%]="s.weight * 100"
                    ></div>
                  </div>
                  <div class="w-16 text-right tabular-nums text-slate-300">
                    {{ s.weight | percent: '1.1-1' }}
                  </div>
                </div>
              }
            </div>
          </div>
        }
      </div>
    } @else {
      <!-- Empty state -->
      <div class="flex flex-col items-center justify-center text-center py-16 px-6">
        <div
          class="w-16 h-16 rounded-2xl bg-slate-800/60 border border-slate-700 flex items-center justify-center mb-4"
        >
          <i class="pi pi-chart-bar text-2xl text-slate-500"></i>
        </div>
        @if (latestPreviewError()) {
          <div class="text-base font-medium text-amber-400 mb-2">Couldn't generate the index yet</div>
          <div
            class="text-sm text-amber-100 bg-slate-900/60 border border-amber-900/50 rounded-lg p-4 max-w-xl text-left leading-relaxed"
          >
            {{ latestPreviewError() }}
          </div>
          @if (latestPreviewHint()) {
            <div class="text-xs text-sky-300 bg-sky-950/30 border border-sky-900/50 rounded-lg px-3 py-2 mt-3 max-w-xl text-left">
              <span class="font-semibold">Suggested fix:</span> {{ latestPreviewHint() }}
            </div>
          }
          @if (latestPreviewDetail()) {
            <details class="mt-4 text-xs text-slate-500 max-w-xl text-left">
              <summary class="cursor-pointer select-none hover:text-slate-300">
                Show technical details
              </summary>
              <pre
                class="mt-2 whitespace-pre-wrap text-[10px] leading-relaxed text-slate-400 bg-slate-900/60 border border-slate-800 rounded p-2"
                >{{ latestPreviewDetail() }}</pre
              >
            </details>
          }
          <div class="text-xs text-slate-400 mt-4">
            Tell the agent how to fix it — for example, "use a different identifier" or "skip the
            header row".
          </div>
        } @else {
          <div class="text-base font-medium text-slate-300 mb-2">No index generated yet</div>
          <div class="text-sm text-slate-500 max-w-md">
            Describe the index you want in the chat. After the agent has enough context (a sample
            file and your weighting rule), it will run a preview and the constituents will appear
            here.
          </div>
        }
      </div>
    }
  `,
})
export class IndexTabComponent {
  trace = input.required<TraceEntry[]>();
  builder = input.required<BuilderView>();
  isComplete = input<boolean>(false);
  missingReasons = input<string[]>([]);
  busy = input<boolean>(false);

  save = output<void>();

  preview = computed<PreviewSummary | null>(() => {
    const successful = [...this.trace()]
      .reverse()
      .find((t) => t.tool === 'preview' && !t.error && t.result_summary);
    if (!successful?.result_summary) return null;
    const r = successful.result_summary as Partial<PreviewSummary> & { ok?: boolean };
    if (r.ok === false) return null;
    if (r.row_count === undefined || !r.columns) return null;
    return {
      node: r.node || '?',
      row_count: r.row_count,
      columns: r.columns,
      preview_rows: r.preview_rows || [],
      weight_sum: r.weight_sum,
      sector_breakdown: r.sector_breakdown,
    };
  });

  private latestPreviewFailure = computed<{
    error: string;
    error_detail?: string;
    hint?: string;
  } | null>(() => {
    const last = [...this.trace()].reverse().find((t) => t.tool === 'preview');
    if (!last) return null;
    if (last.error) return { error: last.error };
    const r = (last.result_summary || {}) as {
      ok?: boolean;
      error?: string;
      error_detail?: string;
      hint?: string;
    };
    if (r.ok === false && r.error) {
      return { error: r.error, error_detail: r.error_detail, hint: r.hint };
    }
    return null;
  });

  latestPreviewError = computed<string | null>(() => this.latestPreviewFailure()?.error ?? null);
  latestPreviewDetail = computed<string | null>(
    () => this.latestPreviewFailure()?.error_detail ?? null,
  );
  latestPreviewHint = computed<string | null>(
    () => this.latestPreviewFailure()?.hint ?? null,
  );

  weightOk = computed<boolean>(() => {
    const w = this.preview()?.weight_sum;
    return w !== undefined && Math.abs(w - 1.0) < 1e-3;
  });

  weightDelta = computed<number>(() => {
    const w = this.preview()?.weight_sum;
    return w !== undefined ? w - 1.0 : 0;
  });

  visibleColumns = computed<string[]>(() => {
    const cols = this.preview()?.columns ?? [];
    const preferred = [
      'identifier',
      'ticker',
      'name',
      'sector',
      'country',
      'currency',
      'price',
      'weight',
      'quantity',
    ];
    const ordered = preferred.filter((c) => cols.includes(c));
    const rest = cols.filter((c) => !ordered.includes(c));
    return [...ordered, ...rest].slice(0, 9);
  });

  realizedNotional = computed<number | null>(() => {
    const rows = this.preview()?.preview_rows ?? [];
    const cnt = this.preview()?.row_count ?? 0;
    if (rows.length === 0 || cnt === 0) return null;
    if (!this.preview()?.columns?.includes('quantity') || !this.preview()?.columns?.includes('price')) {
      return null;
    }
    // We only have the preview window, but for the cap-weight & client-weight cases the
    // quantity column already encodes the full notional split. Approximate by scaling the
    // sum of (qty * price) over preview rows by the proportion they represent.
    let sum = 0;
    for (const r of rows) {
      const q = Number((r as any).quantity);
      const p = Number((r as any).price);
      if (Number.isFinite(q) && Number.isFinite(p)) sum += q * p;
    }
    if (sum === 0) return null;
    if (rows.length === cnt) return sum;
    return (sum / rows.length) * cnt;
  });

  realizedShort(): string {
    const v = this.realizedNotional();
    if (v === null) return '—';
    if (Math.abs(v) >= 1_000_000_000)
      return (v / 1_000_000_000).toLocaleString(undefined, { maximumFractionDigits: 2 }) + 'B';
    if (Math.abs(v) >= 1_000_000)
      return (v / 1_000_000).toLocaleString(undefined, { maximumFractionDigits: 2 }) + 'M';
    if (Math.abs(v) >= 1_000)
      return (v / 1_000).toLocaleString(undefined, { maximumFractionDigits: 2 }) + 'K';
    return v.toLocaleString(undefined, { maximumFractionDigits: 0 });
  }

  formatMoney(amount: number, currency: string): string {
    if (Math.abs(amount) >= 1_000_000)
      return (
        (amount / 1_000_000).toLocaleString(undefined, { maximumFractionDigits: 1 }) + 'M ' + currency
      );
    return amount.toLocaleString() + ' ' + currency;
  }

  prettyHeader(col: string): string {
    return col.replace(/_/g, ' ');
  }

  isNumericCol(col: string): boolean {
    return ['weight', 'price', 'quantity', 'market_cap_usd', 'shares_outstanding'].includes(col);
  }

  cellText(row: Record<string, unknown>, col: string): string {
    const v = row[col];
    if (v === null || v === undefined) return '';
    if (typeof v === 'number') {
      if (col === 'weight') return (v as number).toFixed(4);
      if (col === 'quantity' || col === 'price' || col === 'market_cap_usd')
        return (v as number).toLocaleString(undefined, { maximumFractionDigits: 2 });
    }
    return String(v);
  }
}
