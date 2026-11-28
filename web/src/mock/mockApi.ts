// In-memory backend for VITE_MOCK=1. Same Api interface as the HTTP client,
// with small delays so loading states are visible.

import type { Api } from "../api";
import { normalizeJob, summarize } from "../api";
import type { Draft, JobState } from "../types";
import { buildSampleGlb } from "./glb";
import { sampleSvg } from "./drawing";
import { otherDrafts, sampleDraft } from "./sample";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const now = () => new Date().toISOString();

const drafts = new Map<string, Draft>();
for (const d of [sampleDraft(), ...otherDrafts()]) drafts.set(d.id, d);

const RELEASE_STEPS = [
  "Create item",
  "Create make method",
  "Create operations",
  "Create inspection plan",
  "Attach drawing",
  "Read back from Carbon",
  "Compare with draft",
];

interface MockJob { draftId: string; started: number; failed?: string }
const jobs = new Map<string, MockJob>();
const STEP_MS = 650;

function get(id: string): Draft {
  const d = drafts.get(id);
  if (!d) throw new Error(`404 draft ${id} not found`);
  return d;
}

function record(d: Draft, e: Record<string, unknown>) {
  d.edits.push({ at: now(), by: "engineer", ...e });
  if (d.status === "drafted") d.status = "in_review";
}

function markAccepted(c: { confidence: Draft["drawing"]["confidence"] }) {
  c.confidence = { ...c.confidence, ready: true, reasons: [], score: Math.max(c.confidence.score, 0.99) };
}

export const mockApi: Api = {
  async listDrafts() {
    await wait(120);
    return [...drafts.values()].map((d) => summarize(d as unknown as Record<string, unknown>))
      .sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""));
  },

  async getDraft(id) {
    await wait(150);
    return clone(get(id));
  },

  async uploadPart(f) {
    await wait(900);
    const d = sampleDraft();
    d.id = `d-${Math.random().toString(36).slice(2, 8)}`;
    d.part = {
      ...d.part, part_number: f.part_number, revision: f.revision || "A", description: f.description,
      material: f.material || null, quantity: f.quantity ? Number(f.quantity) : null, step_path: `uploads/${f.file.name}`,
    };
    d.geometry.source_file = f.file.name;
    for (const x of [d.routing, d.inspection, d.drawing]) { x.part_number = f.part_number; x.revision = d.part.revision; }
    if (d.part.quantity != null) d.routing.questions = [];
    if (!d.part.material) d.routing.questions.unshift("Material is not given. Times assume 6061-T6; enter the material.");
    d.status = "drafted";
    d.edits = [{ at: now(), by: "system", action: "drafted", target: "draft", detail: `Draft created from ${f.file.name}` }];
    drafts.set(d.id, d);
    return { id: d.id };
  },

  async patchOperation(id, seq, patch) {
    await wait(120);
    const d = get(id);
    const op = d.routing.operations.find((o) => o.seq === seq);
    if (!op) throw new Error(`404 operation ${seq}`);
    const { accept, ...fields } = patch;
    for (const [k, v] of Object.entries(fields)) {
      const old = (op as unknown as Record<string, unknown>)[k];
      if (old === v) continue;
      (op as unknown as Record<string, unknown>)[k] = v;
      record(d, { action: "edit", target: `op ${seq}`, field: k, old, new: v });
    }
    if (accept && !op.confidence.ready) {
      record(d, { action: "accept", target: `op ${seq}`, detail: op.confidence.reasons.join(" ") });
      markAccepted(op);
    }
    return clone(d);
  },

  async patchCharacteristic(id, charId, patch) {
    await wait(120);
    const d = get(id);
    const c = d.inspection.characteristics.find((x) => x.id === charId);
    if (!c) throw new Error(`404 characteristic ${charId}`);
    const { accept, ...fields } = patch;
    for (const [k, v] of Object.entries(fields)) {
      const old = (c as unknown as Record<string, unknown>)[k];
      if (JSON.stringify(old) === JSON.stringify(v)) continue;
      (c as unknown as Record<string, unknown>)[k] = v;
      record(d, { action: "edit", target: charId, field: k, old, new: v });
    }
    if (accept && !c.confidence.ready) {
      record(d, { action: "accept", target: charId, detail: c.confidence.reasons.join(" ") });
      markAccepted(c);
    }
    return clone(d);
  },

  async answer(id, answers) {
    await wait(200);
    const d = get(id);
    for (const a of answers) {
      d.routing.questions = d.routing.questions.filter((q) => q !== a.question);
      record(d, { action: "answer", target: "question", field: a.question, new: a.answer });
      if (/lot size/i.test(a.question) && Number(a.answer) > 0) d.part.quantity = Number(a.answer);
      if (/material/i.test(a.question)) d.part.material = a.answer;
    }
    return clone(d);
  },

  async approve(id, by, acceptFlagged) {
    await wait(250);
    const d = get(id);
    const flagged = [
      ...d.routing.operations.filter((o) => !o.confidence.ready).map((o) => `op ${o.seq}`),
      ...d.inspection.characteristics.filter((c) => !c.confidence.ready).map((c) => c.id),
    ];
    if (flagged.length && !acceptFlagged) throw new Error(`409 ${flagged.length} flagged lines`);
    d.status = "approved";
    d.approved_by = by;
    d.approved_at = now();
    d.edits.push({ at: d.approved_at, by, action: "approve", target: "draft",
      detail: flagged.length ? `Approved with flagged lines accepted: ${flagged.join(", ")}` : "Approved" });
    return clone(d);
  },

  async release(id) {
    await wait(150);
    const d = get(id);
    if (d.status !== "approved") throw new Error(`409 draft is ${d.status}, not approved`);
    d.status = "releasing";
    const jobId = `job-${Math.random().toString(36).slice(2, 8)}`;
    jobs.set(jobId, { draftId: id, started: Date.now() });
    return { job_id: jobId };
  },

  async getJob(jobId): Promise<JobState> {
    await wait(60);
    const j = jobs.get(jobId);
    if (!j) throw new Error(`404 job ${jobId}`);
    const d = get(j.draftId);
    const total = RELEASE_STEPS.length;
    const step = Math.min(total, Math.floor((Date.now() - j.started) / STEP_MS) + 1);
    const done = Date.now() - j.started >= STEP_MS * total;
    if (!done) return normalizeJob(jobId, { status: "running", step, total, message: RELEASE_STEPS[step - 1] });
    if (d.status !== "released") {
      d.status = "released";
      d.edits.push({ at: now(), by: "system", action: "release", target: "draft", detail: "Released to Carbon" });
    }
    const n = d.routing.operations.length;
    return normalizeJob(jobId, {
      status: "done", step: total, total, message: "Released",
      result: {
        draft_id: d.id, ok: true,
        carbon_item_id: `itm_${d.part.part_number.replace(/\W/g, "").toLowerCase()}`,
        carbon_make_method_id: "mm_7f3a21",
        carbon_operation_ids: Array.from({ length: n }, (_, i) => `op_${(0x4c10 + i).toString(16)}`),
        carbon_inspection_plan_id: "ip_2b90e4",
        calls: 9 + n + d.inspection.characteristics.length,
        error: null, readback_diff: [],
      },
    });
  },

  async getFile(id: string, name: string, kind: "binary" | "text") {
    await wait(100);
    const d = get(id);
    if (name.endsWith(".glb")) return buildSampleGlb() as never;
    if (name.endsWith(".svg")) return sampleSvg(d) as never;
    throw new Error(`404 ${name} (${kind})`);
  },
};
