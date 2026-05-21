import { Component, effect, inject, input, output, signal, computed } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CardModule } from 'primeng/card';
import { TooltipModule } from 'primeng/tooltip';
import { MessageService } from 'primeng/api';
import { ApiService, UploadView } from '../../../core/api.service';
import {
  COLUMN_ROLE_OPTIONS,
  defaultInputIdFromFilename,
  roleToInputColumn,
} from '../column-roles';

interface FileMappingDraft {
  file_id: string;
  input_id: string;
  label: string;
  /** When true, skip_rows = 1 (row 0 is a header) */
  skip_first_row: boolean;
  colRoles: Record<string, string>;
}

@Component({
  selector: 'ic-mapping-confirm',
  standalone: true,
  imports: [CommonModule, FormsModule, ButtonModule, CardModule, TooltipModule],
  template: `
    @if (unbound().length > 0) {
      <div class="mb-4 space-y-3">
        <h3 class="text-sm font-semibold text-slate-200">Confirm column mapping</h3>
        <p class="text-xs text-slate-500 leading-relaxed max-w-3xl">
          Map each file column to what it <span class="text-slate-400">represents</span> — in plain
          language, not code names. The engine will use this so your index runs the same every time. You
          can still use the chat below for strategy; this step only binds files.
        </p>
        @for (u of unbound(); track u.file_id) {
          <p-card
            [styleClass]="'bg-slate-900/40 border-slate-800 shadow-none '"
          >
            <ng-template pTemplate="header">
              <div
                class="px-3 py-2 border-b border-slate-800 flex items-center justify-between gap-2"
              >
                <div class="min-w-0">
                  <div class="text-sm font-medium text-slate-200 truncate" [title]="u.filename">
                    {{ u.filename }}
                  </div>
                  <div class="text-[10px] text-slate-500">
                    {{ u.row_count }} rows ·
                    @if (u.header_likely) {
                      <span class="text-amber-400/90">we detected a possible header row</span>
                    } @else {
                      first row will be treated as data unless you check below
                    }
                  </div>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                  <p-button
                    [label]="applying() === u.file_id ? 'Saving…' : 'Save mapping'"
                    icon="pi pi-check"
                    [disabled]="applying() !== null || !isDraftValid(u.file_id)"
                    [size]="'small'"
                    (onClick)="apply(u.file_id)"
                  />
                </div>
              </div>
            </ng-template>
            <div class="p-3 space-y-3 text-sm">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="block text-[10px] uppercase tracking-wide text-slate-500 mb-1"
                    >Name for this input in the strategy (id)</label
                  >
                  <input
                    class="w-full text-xs bg-slate-950/80 border border-slate-700 rounded-md px-2 py-1.5 text-slate-200 font-mono"
                    [ngModel]="draft(u).input_id"
                    (ngModelChange)="patchDraft(u.file_id, { input_id: $event })"
                    spellcheck="false"
                  />
                </div>
                <div>
                  <label class="block text-[10px] uppercase tracking-wide text-slate-500 mb-1"
                    >Label (shown in UI)</label
                  >
                  <input
                    class="w-full text-xs bg-slate-950/80 border border-slate-700 rounded-md px-2 py-1.5 text-slate-200"
                    [ngModel]="draft(u).label"
                    (ngModelChange)="patchDraft(u.file_id, { label: $event })"
                  />
                </div>
              </div>
              <label class="flex items-start gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  [ngModel]="draft(u).skip_first_row"
                  (ngModelChange)="patchDraft(u.file_id, { skip_first_row: $event })"
                  class="mt-0.5 rounded border-slate-600"
                />
                <span class="text-xs text-slate-400">
                  First row is column titles (e.g. “ISIN”, “Market Value”) — not a data row. We will
                  skip it when building the table.
                </span>
              </label>
              <div class="overflow-x-auto border border-slate-800/80 rounded-md">
                <table class="w-full text-xs border-collapse min-w-[520px]">
                  <thead>
                    <tr class="bg-slate-900/80 text-slate-500 text-left">
                      <th class="p-2 w-[22%]">Column</th>
                      <th class="p-2 w-[28%]">Sample</th>
                      <th class="p-2 w-[50%]">This column is…</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (h of u.headers; track h) {
                      <tr class="border-t border-slate-800/80">
                        <td class="p-2 align-top">
                          <div class="font-mono text-slate-300">{{ h }}</div>
                          @if (headerHint(u, h); as lab) {
                            <div class="text-[10px] text-slate-500 mt-0.5">Header text: {{ lab }}</div>
                          }
                        </td>
                        <td class="p-2 align-top text-slate-500 font-mono break-all">
                          {{ cellPreview(u, h) }}
                        </td>
                        <td class="p-2 align-top">
                          <select
                            class="w-full max-w-md text-xs bg-slate-950 border border-slate-700 rounded-md px-2 py-1.5 text-slate-200"
                            [ngModel]="draft(u).colRoles[h]"
                            (ngModelChange)="setColRole(u.file_id, h, $event)"
                            [pTooltip]="roleHintFor(draft(u).colRoles[h])"
                            tooltipPosition="left"
                            tooltipStyleClass="text-[11px]! max-w-xs!"
                          >
                            @for (opt of roleOptions; track opt.value) {
                              <option [ngValue]="opt.value">{{ opt.label }}</option>
                            }
                          </select>
                        </td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>
              @if (getValidationError(u.file_id); as err) {
                <div class="text-xs text-amber-300/90">{{ err }}</div>
              }
            </div>
          </p-card>
        }
      </div>
    }
  `,
})
export class MappingConfirmComponent {
  private api = inject(ApiService);
  private toast = inject(MessageService);

  uploads = input.required<UploadView[]>();
  sessionId = input.required<string>();
  refetch = output<void>();

  roleOptions = COLUMN_ROLE_OPTIONS;
  unbound = computed(() => this.uploads().filter((u) => u.input_id == null));

  /** draft state keyed by file_id */
  private drafts = signal<Record<string, FileMappingDraft>>({});
  private lastSessionId = '';
  applying = signal<string | null>(null);

  constructor() {
    effect(
      () => {
        const sid = this.sessionId();
        if (sid !== this.lastSessionId) {
          this.lastSessionId = sid;
          this.drafts.set({});
        }
        for (const u of this.unbound()) {
          const current = this.drafts();
          if (current[u.file_id]) continue;
          this.drafts.set({
            ...current,
            [u.file_id]: this.initialDraft(u),
          });
        }
      },
      { allowSignalWrites: true },
    );
  }

  private initialDraft(u: UploadView): FileMappingDraft {
    const colRoles: Record<string, string> = {};
    for (const h of u.headers) {
      colRoles[h] = '__unused__';
    }
    return {
      file_id: u.file_id,
      input_id: defaultInputIdFromFilename(u.filename),
      label: u.filename.replace(/\.[^.]+$/, '') || u.filename,
      skip_first_row: Boolean(u.header_likely),
      colRoles,
    };
  }

  draft(u: UploadView): FileMappingDraft {
    return this.drafts()[u.file_id] ?? this.initialDraft(u);
  }

  patchDraft(
    fileId: string,
    part: Partial<Pick<FileMappingDraft, 'input_id' | 'label' | 'skip_first_row'>>,
  ) {
    const d = this.drafts();
    const cur = d[fileId];
    if (!cur) return;
    this.drafts.set({ ...d, [fileId]: { ...cur, ...part } });
  }

  setColRole(fileId: string, col: string, value: string) {
    const d = this.drafts();
    const cur = d[fileId];
    if (!cur) return;
    this.drafts.set({
      ...d,
      [fileId]: { ...cur, colRoles: { ...cur.colRoles, [col]: value } },
    });
  }

  cellPreview(u: UploadView, col: string): string {
    const rows = u.sample_rows ?? [];
    const bits: string[] = [];
    for (let i = 0; i < Math.min(2, rows.length); i++) {
      const v = rows[i][col];
      if (v === undefined || v === null) continue;
      const s = String(v);
      if (s.length > 40) bits.push(s.slice(0, 40) + '…');
      else bits.push(s);
    }
    return bits.length ? bits.join(' · ') : '—';
  }

  /** If row0 might be a header, show that cell for context */
  headerHint(u: UploadView, col: string): string | null {
    const idx = u.headers.indexOf(col);
    if (idx < 0) return null;
    const r = u.original_first_row;
    if (!r || !r.length || idx >= r.length) return null;
    return r[idx] || null;
  }

  roleHintFor(role: string | undefined): string {
    if (!role) return '';
    return COLUMN_ROLE_OPTIONS.find((o) => o.value === role)?.shortHint ?? '';
  }

  getValidationError(fileId: string): string | null {
    const dup = this._validateDuplicateInputIds();
    if (dup) return dup;
    const d = this.drafts()[fileId];
    if (!d) return null;
    return this._validationErrorForDraft(d);
  }

  private _validateDuplicateInputIds(): string | null {
    const seen = new Set<string>();
    for (const u of this.unbound()) {
      const id = this.drafts()[u.file_id]?.input_id?.trim();
      if (!id) continue;
      if (seen.has(id)) {
        return 'Each file needs a unique strategy input id. Change one of the “Name for this input in the strategy” values.';
      }
      seen.add(id);
    }
    return null;
  }

  isDraftValid(fileId: string): boolean {
    return this.getValidationError(fileId) == null;
  }

  private _validationErrorForDraft(d: FileMappingDraft): string | null {
    if (!/^[a-z0-9_]+$/i.test(d.input_id.trim())) {
      return 'Strategy input id: use only letters, numbers, and underscores.';
    }
    const cols: NonNullable<ReturnType<typeof roleToInputColumn>>[] = [];
    for (const h of Object.keys(d.colRoles)) {
      const ic = roleToInputColumn(h, d.colRoles[h]);
      if (ic) cols.push(ic);
    }
    if (!cols.some((c) => c.semantic === 'security_identifier')) {
      return 'Choose at least one column that identifies each security (ISIN, SEDOL, ticker, or similar).';
    }
    return null;
  }

  private _validationErrorForApply(d: FileMappingDraft): string | null {
    const dup = this._validateDuplicateInputIds();
    if (dup) return dup;
    const e = this._validationErrorForDraft(d);
    if (e) return e;
    return null;
  }

  apply(fileId: string) {
    const d = this.drafts()[fileId];
    if (!d) return;
    const err = this._validationErrorForApply(d);
    if (err) {
      this.toast.add({ severity: 'warn', summary: 'Check mapping', detail: err, life: 8000 });
      return;
    }
    const u = this.uploads().find((x) => x.file_id === fileId);
    if (!u) return;
    const columns: NonNullable<ReturnType<typeof roleToInputColumn>>[] = [];
    for (const h of u.headers) {
      const ic = roleToInputColumn(h, d.colRoles[h] ?? '__unused__');
      if (ic) columns.push(ic);
    }
    this.applying.set(fileId);
    this.api
      .invokeTool(this.sessionId(), 'declare_input_contract', {
        file_id: fileId,
        input_id: d.input_id.trim(),
        label: d.label.trim() || d.input_id.trim(),
        description: 'Declared from the column mapping panel.',
        required: true,
        skip_rows: d.skip_first_row ? 1 : 0,
        columns,
      })
      .subscribe({
        next: () => {
          this.applying.set(null);
          this.toast.add({
            severity: 'success',
            summary: 'Mapping saved',
            detail: u.filename,
            life: 4000,
          });
          this.refetch.emit();
        },
        error: (err) => {
          this.applying.set(null);
          const det = err?.error?.detail ?? err?.message ?? 'Unknown error';
          this.toast.add({ severity: 'error', summary: 'Could not save mapping', detail: det, life: 10000 });
        },
      });
  }
}
