import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { InputTextModule } from 'primeng/inputtext';
import { TagModule } from 'primeng/tag';
import { ToastModule } from 'primeng/toast';
import { DialogModule } from 'primeng/dialog';
import { TooltipModule } from 'primeng/tooltip';
import { MessageService } from 'primeng/api';
import {
  ApiService,
  ChatMessage,
  HealthResponse,
  SessionView,
} from '../../core/api.service';
import { ChatPanelComponent } from './components/chat-panel.component';
import { IndexTabComponent } from './components/index-tab.component';
import { StrategyTabComponent } from './components/strategy-tab.component';
import { ReasoningTabComponent } from './components/reasoning-tab.component';
import { MappingConfirmComponent } from './components/mapping-confirm.component';

type TabId = 'index' | 'strategy' | 'reasoning';

interface TabDef {
  id: TabId;
  label: string;
  icon: string;
}

@Component({
  selector: 'ic-scratchpad',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    ButtonModule,
    InputTextModule,
    TagModule,
    ToastModule,
    DialogModule,
    TooltipModule,
    ChatPanelComponent,
    IndexTabComponent,
    StrategyTabComponent,
    ReasoningTabComponent,
    MappingConfirmComponent,
  ],
  providers: [MessageService],
  templateUrl: './scratchpad.page.html',
  styleUrl: './scratchpad.page.css',
})
export class ScratchpadPage implements OnInit {
  private api = inject(ApiService);
  private toast = inject(MessageService);

  health = signal<HealthResponse | null>(null);
  healthError = signal<string | null>(null);

  session = signal<SessionView | null>(null);
  busy = signal<boolean>(false);
  uploading = signal<boolean>(false);

  activeTab = signal<TabId>('index');

  saveDialogOpen = signal<boolean>(false);
  saveName = '';

  tabs: TabDef[] = [
    { id: 'index', label: 'Index', icon: 'pi-chart-bar' },
    { id: 'strategy', label: 'Strategy', icon: 'pi-sitemap' },
    { id: 'reasoning', label: 'Reasoning', icon: 'pi-sparkles' },
  ];

  messages = computed<ChatMessage[]>(() => {
    const s = this.session();
    if (!s) {
      return [
        {
          role: 'system',
          content: 'Loading session…',
          timestamp: new Date().toISOString(),
        },
      ];
    }
    if (s.messages.length === 0) {
      return [
        {
          role: 'agent',
          content:
            "Hi — I'm here to help you build a custom equity index.\n\nWhen you attach files, use “Confirm column mapping” (above the Index / Strategy / Reasoning tabs) to tell the app what each column means. You can still describe the strategy in this chat.",
          timestamp: new Date().toISOString(),
        },
      ];
    }
    return s.messages;
  });

  uploadCount = computed<number>(() => this.session()?.uploads.length ?? 0);
  hasIndex = computed<boolean>(() => {
    const trace = this.session()?.trace ?? [];
    return trace.some(
      (t) =>
        t.tool === 'preview' &&
        !t.error &&
        (t.result_summary as { ok?: boolean })?.ok !== false,
    );
  });

  ngOnInit(): void {
    this.api.health().subscribe({
      next: (h) => this.health.set(h),
      error: (err) => this.healthError.set(`Backend unreachable: ${err?.message ?? 'unknown'}`),
    });
    this.startNewSession();
  }

  startNewSession(): void {
    this.api.createSession().subscribe({
      next: ({ session_id }) => {
        this.activeTab.set('index');
        this.refreshSession(session_id);
      },
      error: (err) =>
        this.toast.add({
          severity: 'error',
          summary: 'Could not start session',
          detail: err?.message ?? 'unknown error',
        }),
    });
  }

  refreshSession(sessionId: string): void {
    this.api.getSession(sessionId).subscribe({
      next: (state) => this.session.set(state),
      error: (err) =>
        this.toast.add({
          severity: 'error',
          summary: 'Could not load session',
          detail: err?.message ?? 'unknown error',
        }),
    });
  }

  send(text: string): void {
    const s = this.session();
    if (!s) return;
    this.busy.set(true);
    this.api.postMessage(s.id, text).subscribe({
      next: (response) => {
        this.session.set(response.state);
        if (response.error) {
          this.toast.add({
            severity: 'warn',
            summary: 'Agent error',
            detail: response.reply,
          });
        }
        // Auto-switch to Index tab when a fresh successful preview lands.
        if (this.hasIndex() && this.activeTab() === 'index') {
          /* already there, nothing to do */
        }
        this.busy.set(false);
      },
      error: (err) => {
        this.toast.add({
          severity: 'error',
          summary: 'Message failed',
          detail: err?.message ?? 'unknown error',
        });
        this.busy.set(false);
      },
    });
  }

  upload(file: File): void {
    const s = this.session();
    if (!s) return;
    this.uploading.set(true);
    this.api.uploadFile(s.id, file).subscribe({
      next: () => {
        this.uploading.set(false);
        this.refreshSession(s.id);
        this.toast.add({
          severity: 'success',
          summary: 'Attached',
          detail: `${file.name} — tell the agent how to use it.`,
          life: 3000,
        });
      },
      error: (err) => {
        this.toast.add({
          severity: 'error',
          summary: 'Upload failed',
          detail: err?.error?.detail ?? err?.message ?? 'unknown error',
        });
        this.uploading.set(false);
      },
    });
  }

  openSaveDialog(): void {
    const s = this.session();
    if (!s) return;
    this.saveName = s.builder.name || '';
    this.saveDialogOpen.set(true);
  }

  doSave(): void {
    const s = this.session();
    if (!s) return;
    this.busy.set(true);
    this.api.saveStrategy(s.id, this.saveName.trim() || undefined).subscribe({
      next: (resp) => {
        this.busy.set(false);
        this.saveDialogOpen.set(false);
        this.refreshSession(s.id);
        this.toast.add({
          severity: 'success',
          summary: 'Strategy saved',
          detail: resp.path,
          life: 5000,
        });
      },
      error: (err) => {
        this.busy.set(false);
        this.toast.add({
          severity: 'error',
          summary: 'Save failed',
          detail: err?.error?.detail ?? err?.message ?? 'unknown error',
          life: 8000,
        });
      },
    });
  }
}
