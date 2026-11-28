import type {
  CharacteristicPatch, Draft, DraftSummary, JobState, OperationPatch, ReleaseResult,
} from "./types";
import { countFlags } from "./flags";

export interface UploadFields {
  file: File;
  part_number: string;
  revision: string;
  description: string;
  material: string;
  quantity: string;
}

export interface Api {
  listDrafts(): Promise<DraftSummary[]>;
  getDraft(id: string): Promise<Draft>;
  uploadPart(f: UploadFields): Promise<{ id: string | null }>;
  patchOperation(id: string, seq: number, patch: OperationPatch): Promise<Draft>;
  patchCharacteristic(id: string, charId: string, patch: CharacteristicPatch): Promise<Draft>;
  answer(id: string, answers: { question: string; answer: string }[]): Promise<Draft>;
  approve(id: string, by: string, acceptFlagged: boolean): Promise<Draft>;
  release(id: string): Promise<{ job_id: string }>;
  getJob(jobId: string): Promise<JobState>;
  /** GET /files/{draft_id}/{name}. kind selects the body decoding. */
  getFile(id: string, name: string, kind: "binary"): Promise<ArrayBuffer>;
  getFile(id: string, name: string, kind: "text"): Promise<string>;
}

export const MOCK = import.meta.env.VITE_MOCK === "1" || import.meta.env.VITE_MOCK === "true";
const BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function req(path: string, init?: RequestInit): Promise<unknown> {
  const r = await fetch(BASE + path, init);
  const text = await r.text();
  let body: unknown = text;
  try { body = text ? JSON.parse(text) : null; } catch { /* plain text */ }
  if (!r.ok) {
    const detail = body && typeof body === "object" && "detail" in body
      ? JSON.stringify((body as { detail: unknown }).detail)
      : String(text || r.statusText);
    throw new ApiError(r.status, `${r.status} ${detail}`);
  }
  return body;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function isDraft(x: unknown): x is Draft {
  return !!x && typeof x === "object" && "routing" in x && "inspection" in x && "id" in x;
}

export function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

/** Last edit timestamp, used when the list endpoint has no updated_at. */
function lastEditTime(d: Draft): string | null {
  for (let i = d.edits.length - 1; i >= 0; i--) {
    const e = d.edits[i];
    const t = (e.at ?? e.timestamp ?? e.time) as string | undefined;
    if (t) return t;
  }
  return d.approved_at ?? null;
}

export function summarize(x: Record<string, unknown>): DraftSummary {
  if (isDraft(x)) {
    const f = countFlags(x);
    return {
      id: x.id,
      part_number: x.part.part_number,
      revision: x.part.revision,
      description: x.part.description,
      status: x.status,
      flags: f.total,
      questions: x.routing.questions.length,
      updated_at: ((x as unknown as Record<string, unknown>).updated_at as string | undefined) ?? lastEditTime(x),
    };
  }
  const part = (x.part ?? {}) as Record<string, unknown>;
  return {
    id: String(x.id ?? x.draft_id),
    part_number: String(x.part_number ?? part.part_number ?? ""),
    revision: String(x.revision ?? part.revision ?? ""),
    description: String(x.description ?? part.description ?? ""),
    status: (x.status as DraftSummary["status"]) ?? "drafted",
    flags: Number(x.flag_count ?? x.flags ?? 0),
    questions: Number(x.question_count ?? x.questions ?? 0),
    updated_at: (x.updated_at ?? x.updated ?? x.created_at ?? null) as string | null,
  };
}

/** Accepts the likely shapes of GET /jobs/{id} and maps them onto JobState. */
export function normalizeJob(id: string, x: Record<string, unknown>): JobState {
  const raw = String(x.status ?? x.state ?? "running").toLowerCase();
  const state: JobState["state"] =
    ["done", "succeeded", "success", "complete", "completed", "finished"].includes(raw) ? "done"
      : ["failed", "error"].includes(raw) ? "failed"
        : ["queued", "pending"].includes(raw) ? "queued" : "running";
  const result = (x.result ?? null) as ReleaseResult | null;
  const error = (x.error as string | undefined) ?? (result && !result.ok ? result.error ?? "Release failed" : null);
  return {
    id,
    state: result && !result.ok ? "failed" : state,
    step: Number(x.step ?? x.progress ?? x.n ?? 0),
    total: Number(x.total ?? x.steps ?? x.m ?? 0),
    label: String(x.message ?? x.label ?? x.step_name ?? ""),
    result,
    error: error ?? null,
  };
}

const http: Api = {
  async listDrafts() {
    const body = await req("/drafts");
    const rows = Array.isArray(body) ? body : ((body as { drafts?: unknown[] })?.drafts ?? []);
    return (rows as Record<string, unknown>[]).map(summarize);
  },
  async getDraft(id) {
    return (await req(`/drafts/${encodeURIComponent(id)}`)) as Draft;
  },
  async uploadPart(f) {
    const fd = new FormData();
    fd.append("file", f.file, f.file.name);
    fd.append("part_number", f.part_number);
    fd.append("revision", f.revision);
    fd.append("description", f.description);
    if (f.material) fd.append("material", f.material);
    if (f.quantity) fd.append("quantity", f.quantity);
    const body = (await req("/parts", { method: "POST", body: fd })) as Record<string, unknown> | null;
    const id = body?.id ?? body?.draft_id ?? null;
    return { id: id == null ? null : String(id) };
  },
  async patchOperation(id, seq, patch) {
    const b = await req(`/drafts/${encodeURIComponent(id)}/routing/operations/${seq}`, json("PATCH", patch));
    return isDraft(b) ? b : this.getDraft(id);
  },
  async patchCharacteristic(id, charId, patch) {
    const b = await req(`/drafts/${encodeURIComponent(id)}/inspection/${encodeURIComponent(charId)}`, json("PATCH", patch));
    return isDraft(b) ? b : this.getDraft(id);
  },
  async answer(id, answers) {
    const b = await req(`/drafts/${encodeURIComponent(id)}/answers`, json("POST", { answers }));
    return isDraft(b) ? b : this.getDraft(id);
  },
  async approve(id, by, acceptFlagged) {
    const b = await req(`/drafts/${encodeURIComponent(id)}/approve`,
      json("POST", { approved_by: by, accept_flagged: acceptFlagged }));
    return isDraft(b) ? b : this.getDraft(id);
  },
  async release(id) {
    const b = (await req(`/drafts/${encodeURIComponent(id)}/release`, { method: "POST" })) as { job_id: string };
    return { job_id: String(b.job_id) };
  },
  async getJob(jobId) {
    return normalizeJob(jobId, (await req(`/jobs/${encodeURIComponent(jobId)}`)) as Record<string, unknown>);
  },
  async getFile(id: string, name: string, kind: "binary" | "text") {
    const r = await fetch(`${BASE}/files/${encodeURIComponent(id)}/${encodeURIComponent(name)}`);
    if (!r.ok) throw new ApiError(r.status, `${r.status} ${name}`);
    return (kind === "binary" ? r.arrayBuffer() : r.text()) as never;
  },
};

let impl: Promise<Api> | null = null;
export function api(): Promise<Api> {
  if (!impl) impl = MOCK ? import("./mock/mockApi").then((m) => m.mockApi) : Promise.resolve(http);
  return impl;
}
