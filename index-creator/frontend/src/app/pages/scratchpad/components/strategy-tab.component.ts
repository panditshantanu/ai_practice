import { Component, computed, input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { TagModule } from 'primeng/tag';
import { BuilderView } from '../../../core/api.service';
import { humanizeOp } from '../trace-humanize';

@Component({
  selector: 'ic-strategy-tab',
  standalone: true,
  imports: [CommonModule, TagModule],
  template: `
    <div class="space-y-6">
      <!-- Hero -->
      <div>
        <div class="text-[11px] uppercase tracking-widest text-slate-500">Strategy blueprint</div>
        <div class="text-2xl font-semibold mt-0.5 text-slate-100">
          {{ builder().name || 'Untitled strategy' }}
        </div>
        @if (builder().description) {
          <div class="text-sm text-slate-300 mt-2 max-w-3xl">{{ builder().description }}</div>
        } @else if (builder().summary) {
          <div class="text-sm text-slate-300 mt-2 max-w-3xl">{{ builder().summary }}</div>
        } @else {
          <div class="text-sm text-slate-500 italic mt-2">No description yet.</div>
        }
      </div>

      <!-- Settings card -->
      <div class="rounded-xl border border-slate-800 p-4">
        <div class="text-[11px] uppercase tracking-widest text-slate-500 mb-2">Settings</div>
        <div class="grid grid-cols-3 gap-4 text-sm">
          <div>
            <div class="text-[11px] text-slate-500">Asset class</div>
            <div class="text-slate-200 mt-0.5 capitalize">{{ builder().asset_class }}</div>
          </div>
          <div>
            <div class="text-[11px] text-slate-500">Target notional</div>
            <div class="text-slate-200 mt-0.5">
              {{ formatMoney(builder().notional_value.amount, builder().notional_value.currency) }}
            </div>
          </div>
          <div>
            <div class="text-[11px] text-slate-500">Pricing as of</div>
            <div class="text-slate-200 mt-0.5">{{ builder().price_as_of }}</div>
          </div>
        </div>
      </div>

      <!-- Inputs card -->
      <div class="rounded-xl border border-slate-800 p-4">
        <div class="flex items-baseline justify-between mb-3">
          <div class="text-[11px] uppercase tracking-widest text-slate-500">Expected inputs</div>
          <div class="text-[11px] text-slate-500">
            {{ builder().input_contracts.length }} declared
          </div>
        </div>
        @if (builder().input_contracts.length === 0) {
          <div class="text-sm text-slate-500 italic">
            None yet. The agent will declare an input contract for each file the PM uploads.
          </div>
        } @else {
          <div class="space-y-3">
            @for (c of inputContracts(); track c.id) {
              <div class="bg-slate-900/40 border border-slate-800 rounded-lg p-3">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-sm font-medium text-slate-200">{{ c.label || c.id }}</span>
                  <span class="text-[11px] text-slate-500">·</span>
                  <span class="text-[11px] text-slate-400 font-mono">{{ c.id }}</span>
                  @if (c.required) {
                    <p-tag severity="info" value="required"></p-tag>
                  } @else {
                    <p-tag severity="secondary" value="optional"></p-tag>
                  }
                </div>
                @if (c.description) {
                  <div class="text-xs text-slate-400 mt-1">{{ c.description }}</div>
                }
                <div class="mt-2 space-y-0.5 text-xs">
                  @for (col of c.columns; track col.source_name) {
                    <div class="flex items-center gap-2">
                      <span class="text-slate-300 font-mono">{{ col.source_name }}</span>
                      <i class="pi pi-arrow-right text-[9px] text-slate-600"></i>
                      <span class="text-slate-200">{{ describeColumn(col) }}</span>
                    </div>
                  }
                </div>
              </div>
            }
          </div>
        }
      </div>

      <!-- Pipeline card -->
      <div class="rounded-xl border border-slate-800 p-4">
        <div class="flex items-baseline justify-between mb-3">
          <div class="text-[11px] uppercase tracking-widest text-slate-500">How the index is built</div>
          @if (builder().output) {
            <div class="text-[11px] text-slate-400">
              output: <code class="text-sky-300">{{ builder().output }}</code>
            </div>
          }
        </div>
        @if (nodeNames().length === 0) {
          <div class="text-sm text-slate-500 italic">
            No pipelines defined yet. Tell the agent how the index should be assembled — for
            example: "equal-weight every security in the file" or "use the supplied weights".
          </div>
        } @else {
          <div class="space-y-4">
            @for (n of nodeNames(); track n) {
              <div>
                <div class="flex items-center gap-2 mb-1.5">
                  <span class="text-sm font-medium text-slate-200">{{ n }}</span>
                  @if (n === builder().output) {
                    <p-tag severity="success" value="output"></p-tag>
                  }
                </div>
                <ol class="space-y-1.5">
                  @for (op of builder().nodes[n]; track $index) {
                    <li class="flex items-start gap-2.5">
                      <span
                        class="flex-shrink-0 w-5 h-5 rounded-full bg-slate-800 border border-slate-700 text-[10px] flex items-center justify-center text-slate-400 mt-0.5 tabular-nums"
                      >
                        {{ $index + 1 }}
                      </span>
                      <span class="text-sm text-slate-200 leading-relaxed">
                        {{ describeOp(op) }}
                      </span>
                    </li>
                  }
                </ol>
              </div>
            }
          </div>
        }
      </div>
    </div>
  `,
})
export class StrategyTabComponent {
  builder = input.required<BuilderView>();

  nodeNames = computed<string[]>(() => Object.keys(this.builder().nodes ?? {}));

  inputContracts = computed(() =>
    (this.builder().input_contracts ?? []).map(
      (c) => c as unknown as {
        id: string;
        label?: string;
        description?: string;
        required: boolean;
        columns: Array<{
          source_name: string;
          semantic: string;
          identifier_type?: string;
          data_type?: string;
          transform?: { op: string; value: number };
        }>;
      },
    ),
  );

  describeColumn(col: {
    semantic: string;
    identifier_type?: string;
    data_type?: string;
    transform?: { op: string; value: number };
  }): string {
    let role = col.semantic;
    if (col.semantic === 'security_identifier' && col.identifier_type) {
      role = `security identifier (${col.identifier_type})`;
    }
    if (col.semantic === 'ignore') return 'dropped';
    if (col.transform?.op === 'divide_by') {
      return `${role}, divided by ${col.transform.value}`;
    }
    return role;
  }

  describeOp(op: Record<string, unknown>): string {
    return humanizeOp(op);
  }

  formatMoney(amount: number, currency: string): string {
    if (Math.abs(amount) >= 1_000_000)
      return (
        (amount / 1_000_000).toLocaleString(undefined, { maximumFractionDigits: 1 }) +
        'M ' +
        currency
      );
    return amount.toLocaleString() + ' ' + currency;
  }
}
