import { Component, computed, input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ChatMessage, TraceEntry, UploadView } from '../../../core/api.service';
import { humanizeTrace, HumanTrace } from '../trace-humanize';

@Component({
  selector: 'ic-reasoning-tab',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div class="space-y-4">
      <div>
        <div class="text-[11px] uppercase tracking-widest text-slate-500">Agent reasoning</div>
        <div class="text-2xl font-semibold mt-0.5 text-slate-100">What the agent did</div>
        <div class="text-sm text-slate-400 mt-1">
          Step-by-step thinking (when the agent shares it), then a plain-English log of
          changes to your strategy.
        </div>
      </div>

      @if (cotEntries().length > 0) {
        <div class="rounded-xl border border-sky-900/50 bg-sky-950/20 p-4 mb-6">
          <div class="text-[11px] uppercase tracking-widest text-sky-500/90 mb-2">How the agent is thinking</div>
          <ol class="space-y-4">
            @for (c of cotEntries(); track c.at) {
              <li>
                <div class="text-[10px] text-slate-500 font-mono mb-1">{{ c.at | date: 'HH:mm:ss' }}</div>
                <div
                  class="text-sm text-slate-200 whitespace-pre-wrap leading-relaxed pl-0 border-l-2 border-sky-600/50 pl-3"
                >
                  {{ c.text }}
                </div>
              </li>
            }
          </ol>
        </div>
      }

      @if (entries().length === 0 && cotEntries().length === 0) {
        <div
          class="rounded-xl border border-dashed border-slate-700 p-8 text-center text-sm text-slate-500"
        >
          The agent has not left thinking notes or tool actions here yet. Chat with the
          agent to build a strategy; its plan (when provided) and actions will appear
          here.
        </div>
      } @else if (entries().length > 0) {
        <div class="text-[11px] uppercase tracking-widest text-slate-500 mb-2">What changed in your strategy</div>
        <ol class="relative pl-6">
          <div class="absolute left-2 top-2 bottom-2 w-px bg-slate-800"></div>
          @for (e of entries(); track $index) {
            <li class="relative pb-5 last:pb-0">
              <span
                class="absolute -left-[18px] top-1 w-3 h-3 rounded-full border-2"
                [class.border-emerald-500]="e.tone === 'success'"
                [class.bg-emerald-500]="e.tone === 'success'"
                [class.border-sky-500]="e.tone === 'info'"
                [class.bg-sky-500]="e.tone === 'info'"
                [class.border-amber-500]="e.tone === 'error'"
                [class.bg-amber-500]="e.tone === 'error'"
              ></span>
              <div class="text-sm text-slate-200 leading-relaxed">{{ e.text }}</div>
              <div class="text-[10px] text-slate-500 mt-0.5">
                {{ e.timestamp | date: 'HH:mm:ss' }}
              </div>
            </li>
          }
        </ol>
      }
    </div>
  `,
})
export class ReasoningTabComponent {
  trace = input.required<TraceEntry[]>();
  uploads = input<UploadView[]>([]);
  messages = input<ChatMessage[]>([]);

  /** Chain-of-thought lines from agent messages (with timestamps). */
  cotEntries = computed(() => {
    return this.messages()
      .filter((m) => m.role === 'agent' && m.reasoning && m.reasoning.trim().length > 0)
      .map((m) => ({ text: m.reasoning as string, at: m.timestamp }));
  });

  entries = computed<HumanTrace[]>(() => {
    const ups = this.uploads();
    return this.trace()
      .map((t) => humanizeTrace(t, ups))
      .filter((e): e is HumanTrace => e !== null);
  });
}
