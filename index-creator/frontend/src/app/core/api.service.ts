import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';

export interface HealthResponse {
  status: string;
  version: string;
  ollama_model: string;
  security_master_present: boolean;
  strategies_dir: string;
}

export interface ChatMessage {
  role: 'user' | 'agent' | 'system';
  content: string;
  /** Step-by-step plan from the model (chain-of-thought); shown in the Reasoning tab. */
  reasoning?: string | null;
  timestamp: string;
}

export interface TraceEntry {
  tool: string;
  arguments: Record<string, unknown>;
  rationale: string;
  result_summary: Record<string, unknown> | null;
  error: string | null;
  timestamp: string;
}

export interface UploadView {
  file_id: string;
  input_id: string | null;
  filename: string;
  headers: string[];
  sample_rows: Record<string, unknown>[];
  row_count: number;
  header_likely?: boolean;
  original_first_row?: string[];
}

export interface BuilderView {
  schema_version: string;
  name: string;
  description: string;
  summary: string;
  asset_class: string;
  notional_value: { amount: number; currency: string };
  price_as_of: string;
  input_contracts: Array<Record<string, unknown>>;
  nodes: Record<string, Array<Record<string, unknown>>>;
  output: string | null;
  validations: Record<string, unknown>;
  output_spec: Record<string, unknown>;
}

export interface SessionView {
  id: string;
  builder: BuilderView;
  is_complete: [boolean, string[]];
  uploads: UploadView[];
  messages: ChatMessage[];
  trace: TraceEntry[];
}

export interface UploadResponse {
  file_id: string;
  filename: string;
  headers: string[];
  sample_rows: Record<string, unknown>[];
  row_count: number;
  header_likely?: boolean;
  original_first_row?: string[];
}

export interface ToolResult {
  tool: string;
  result: Record<string, unknown>;
}

export interface MessageResponse {
  reply: string;
  tool_results: ToolResult[];
  error: boolean;
  /** Present when the agent used <<<THINKING>>>…<<<END_THINKING>>> in its reply. */
  reasoning?: string | null;
  state: SessionView;
}

export interface PreviewResponse {
  ok: boolean;
  node?: string;
  row_count?: number;
  columns?: string[];
  preview_rows?: Record<string, unknown>[];
  weight_sum?: number;
  sector_breakdown?: Array<{ sector: string | null; weight: number }>;
  error?: string;
}

export interface SaveResponse {
  ok: boolean;
  path: string;
  name: string;
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  private base = environment.apiBaseUrl;

  health(): Observable<HealthResponse> {
    return this.http.get<HealthResponse>(`${this.base}/health`);
  }

  createSession(): Observable<{ session_id: string }> {
    return this.http.post<{ session_id: string }>(`${this.base}/sessions`, {});
  }

  getSession(sessionId: string): Observable<SessionView> {
    return this.http.get<SessionView>(`${this.base}/sessions/${sessionId}`);
  }

  uploadFile(sessionId: string, file: File): Observable<UploadResponse> {
    const form = new FormData();
    form.append('file', file, file.name);
    return this.http.post<UploadResponse>(`${this.base}/sessions/${sessionId}/uploads`, form);
  }

  postMessage(sessionId: string, text: string): Observable<MessageResponse> {
    return this.http.post<MessageResponse>(`${this.base}/sessions/${sessionId}/messages`, { text });
  }

  preview(sessionId: string, node?: string, topN: number = 10): Observable<PreviewResponse> {
    const qs = new URLSearchParams();
    if (node) qs.append('node', node);
    qs.append('top_n', String(topN));
    return this.http.get<PreviewResponse>(`${this.base}/sessions/${sessionId}/preview?${qs.toString()}`);
  }

  saveStrategy(
    sessionId: string,
    name?: string,
    overwrite = false,
  ): Observable<SaveResponse> {
    return this.http.post<SaveResponse>(`${this.base}/sessions/${sessionId}/save`, {
      name,
      overwrite,
    });
  }

  /** Run a session tool (same entry point as the LLM). Used e.g. for column mapping from the UI. */
  invokeTool(
    sessionId: string,
    toolName: string,
    args: Record<string, unknown>,
  ): Observable<Record<string, unknown>> {
    return this.http.post<Record<string, unknown>>(
      `${this.base}/sessions/${sessionId}/tools/${toolName}`,
      args,
    );
  }
}
