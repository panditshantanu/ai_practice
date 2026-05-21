import { AfterViewChecked, Component, ElementRef, ViewChild, computed, input, output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { TextareaModule } from 'primeng/textarea';
import { TooltipModule } from 'primeng/tooltip';
import { ChatMessage, UploadView } from '../../../core/api.service';

@Component({
  selector: 'ic-chat-panel',
  standalone: true,
  imports: [CommonModule, FormsModule, ButtonModule, TextareaModule, TooltipModule],
  template: `
    <div class="flex flex-col h-full bg-slate-950">
      <!-- Header -->
      <div class="px-5 py-3 border-b border-slate-800 flex items-center gap-2">
        <i class="pi pi-comments text-sky-400"></i>
        <div class="text-sm font-medium">Conversation</div>
        <div class="ml-auto text-[11px] text-slate-500">
          {{ messages().length }} messages
        </div>
      </div>

      <!-- Messages -->
      <div #scrollContainer class="flex-1 overflow-y-auto px-5 py-5 space-y-5">
        @for (msg of messages(); track msg.timestamp) {
          @if (msg.role === 'system') {
            <div class="text-xs text-slate-500 italic px-3 py-1 border-l-2 border-slate-700">
              {{ msg.content }}
            </div>
          } @else {
            <div
              class="flex flex-col"
              [class.items-end]="msg.role === 'user'"
              [class.items-start]="msg.role !== 'user'"
            >
              <div class="text-[10px] uppercase tracking-wider text-slate-500 mb-1 px-1">
                {{ msg.role === 'user' ? 'You' : 'Agent' }} ·
                {{ msg.timestamp | date: 'HH:mm' }}
              </div>
              <div
                class="max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap shadow-sm"
                [ngClass]="{
                  'bg-sky-600 text-white rounded-br-sm': msg.role === 'user',
                  'bg-slate-800 text-slate-100 rounded-bl-sm border border-slate-700':
                    msg.role === 'agent'
                }"
              >
                {{ msg.content }}
              </div>
            </div>
          }
        }
        @if (busy()) {
          <div class="flex items-center gap-2 text-sm text-slate-400 px-1">
            <span class="flex gap-1">
              <span class="w-2 h-2 rounded-full bg-sky-400 animate-bounce" style="animation-delay: 0ms"></span>
              <span class="w-2 h-2 rounded-full bg-sky-400 animate-bounce" style="animation-delay: 150ms"></span>
              <span class="w-2 h-2 rounded-full bg-sky-400 animate-bounce" style="animation-delay: 300ms"></span>
            </span>
            <span class="italic">agent is thinking…</span>
          </div>
        }
      </div>

      <!-- Composer -->
      <div class="border-t border-slate-800 bg-slate-900/40 p-3">
        <!-- Attached file chips -->
        @if (uploads().length > 0) {
          <div class="flex flex-wrap gap-1.5 mb-2 px-1">
            @for (u of uploads(); track u.file_id) {
              <div
                class="flex items-center gap-1.5 bg-slate-800 border border-slate-700 rounded-full pl-2 pr-3 py-1 text-xs"
                [pTooltip]="
                  u.row_count + ' rows · columns: ' + u.headers.join(', ') +
                  (u.input_id ? ' · bound to ' + u.input_id : ' · awaiting mapping')
                "
                tooltipPosition="top"
              >
                <i
                  class="pi"
                  [ngClass]="u.input_id ? 'pi-check-circle text-emerald-400' : 'pi-paperclip text-slate-400'"
                ></i>
                <span class="truncate max-w-[180px]">{{ u.filename }}</span>
                <span class="text-slate-500">·</span>
                <span class="text-slate-400">{{ u.row_count }} rows</span>
              </div>
            }
          </div>
        }

        <div
          class="bg-slate-800/60 border border-slate-700 rounded-xl flex items-end gap-1 p-1.5 focus-within:border-sky-500 transition-colors"
        >
          <input
            #fileInput
            type="file"
            class="hidden"
            accept=".csv,.tsv,.xls,.xlsx"
            (change)="onPicked($event)"
          />
          <button
            type="button"
            class="text-slate-400 hover:text-sky-400 hover:bg-slate-700/60 rounded-lg w-9 h-9 flex items-center justify-center transition-colors disabled:opacity-40"
            [disabled]="busy()"
            (click)="fileInput.click()"
            pTooltip="Attach a CSV or Excel file"
            tooltipPosition="top"
          >
            <i class="pi pi-paperclip"></i>
          </button>
          <textarea
            #textArea
            rows="1"
            class="flex-1 bg-transparent border-none outline-none resize-none text-sm py-2 px-1 text-slate-100 placeholder-slate-500 max-h-40"
            placeholder="Describe the index you want to build…"
            [(ngModel)]="draft"
            [disabled]="busy()"
            (input)="autoGrow()"
            (keydown)="onKeydown($event)"
          ></textarea>
          <button
            type="button"
            class="rounded-lg w-9 h-9 flex items-center justify-center transition-colors disabled:opacity-40"
            [disabled]="busy() || !draft.trim()"
            [ngClass]="{
              'bg-sky-600 hover:bg-sky-500 text-white': draft.trim() && !busy(),
              'text-slate-500': !draft.trim() || busy()
            }"
            (click)="onSend()"
            pTooltip="Send (Enter)"
            tooltipPosition="top"
          >
            <i class="pi pi-send"></i>
          </button>
        </div>
        <div class="text-[10px] text-slate-500 mt-1.5 px-2">
          Enter to send · Shift+Enter for newline · paperclip to attach a sample file
        </div>
      </div>
    </div>
  `,
})
export class ChatPanelComponent implements AfterViewChecked {
  messages = input.required<ChatMessage[]>();
  uploads = input<UploadView[]>([]);
  busy = input<boolean>(false);
  send = output<string>();
  uploadFile = output<File>();

  @ViewChild('scrollContainer') private scrollContainer?: ElementRef<HTMLDivElement>;
  @ViewChild('textArea') private textArea?: ElementRef<HTMLTextAreaElement>;

  draft = '';
  private lastMessageCount = 0;

  ngAfterViewChecked(): void {
    if (this.messages().length !== this.lastMessageCount) {
      this.lastMessageCount = this.messages().length;
      queueMicrotask(() => {
        const el = this.scrollContainer?.nativeElement;
        if (el) el.scrollTop = el.scrollHeight;
      });
    }
  }

  onSend(): void {
    const text = this.draft.trim();
    if (!text) return;
    this.send.emit(text);
    this.draft = '';
    this.autoGrow();
  }

  onKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.onSend();
    }
  }

  autoGrow(): void {
    const el = this.textArea?.nativeElement;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 160) + 'px';
  }

  onPicked(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (file) this.uploadFile.emit(file);
    input.value = '';
  }
}
