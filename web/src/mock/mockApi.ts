// In-memory backend for VITE_MOCK=1. Same Api interface and the same rules as
// src/mfgr/api: an edit (or an empty PATCH) confirms the line, approval needs
// every flag edited or explicitly accepted and no open questions, edits after
// approval revoke it. Small delays keep loading states visible.

import type { Api } from "../api";
import { getUser, normalizeJob, summarize } from "../api";
import type { AuditRow, Confidence, Draft, JobState } from "../types";
import { acceptableRefs, questionField } from "../flags";
import { buildSampleGlb } from "./glb";
import { sampleSvg } from "./drawing";
import { otherDrafts, sampleDraft } from "./sample";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const now = () => new Date().toISOString();

const drafts = new Map<string, Draft>();
const audit = new Map<string, AuditRow[]>();
let auditSeq = 0;

function log(id: string, actor: string, action: string, field: string | null, old: unknown, nw: unknown, at = now()) {
  const rows = audit.get(id) ?? [];
  rows.push({ seq: ++auditSeq, draft_id: id, at, actor, action, field, old, new: nw });
  audit.set(id, rows);
}

for (const d of [sampleDraft(), ...otherDrafts()]) {
  drafts.set(d.id, d);
  for (const e of d.edits) {
    if (e.field) log(d.id, String(e.by), "edit", String(e.field), e.old, e.new, String(e.at));
    else log(d.id, String(e.by), String(e.action ?? "drafted"), null, null, e.detail ?? null, String(e.at));
  }
  if (d.status === "approved" || d.status === "released") log(d.id, "engineer", "approve", "status", "in_review", "approved", d.approved_at ?? now());
  if (d.status === "released") log(d.id, "system", "released", "status", "releasing", "released", d.approved_at ?? now());
}

const RELEASE_STEPS = [
  "Create item",
  "Create make method",
  "Create operations",
  "Create inspection plan",
  "Attach drawing",
  "Read back from Carbon",
  "Compare with draft",
];

interface MockJob { draftId: string; started: number }
const jobs = new Map<string, MockJob>();
const STEP_MS = 650;

function err(status: number, msg: string): Error {
  return new Error(`${status}: ${msg}`);
}

function get(id: string): Draft {
  const d = drafts.get(id);
  if (!d) throw err(404, `not found: ${id}`);
  return d;
}

/** Same as Service._editable: approved drafts lose their approval on edit. */
function editable(d: Draft, actor: string) {
  if (d.status === "releasing") throw err(409, "draft is being released; wait for the release job to finish");
  if (d.status === "released") throw err(409, "draft is released; changes go into a new revision");
  if (d.status === "approved") {
    log(d.id, actor, "approval_revoked", "approved_by", d.approved_by, null);
    d.approved_by = null;
    d.approved_at = null;
  }
  d.status = "in_review";
}

const confirm = (c: Confidence): Confidence => ({ ...c, ready: true, reasons: ["engineer confirmed"] });

function applyEdit(d: Draft, obj: Record<string, unknown>, path: string, changes: Record<string, unknown>, actor: string) {
  const at = now();
  for (const [k, v] of Object.entries(changes)) {
    if (k === "accept" || k === "user") continue;
    const old = obj[k];
    if (JSON.stringify(old) === JSON.stringify(v)) continue;
    if (["setup_min", "run_min_per_part", "machine_min_per_part", "plus", "minus"].includes(k) && (typeof v !== "number" || v < 0)) {
      throw err(422, `${k} must be a non-negative number`);
    }
    obj[k] = v;
    log(d.id, actor, "edit", `${path}.${k}`, old, v, at);
    d.edits.push({ at, by: actor, field: `${path}.${k}`, old, new: v });
  }
  const conf = obj.confidence as Confidence;
  if (!conf.ready || conf.reasons[0] !== "engineer confirmed") {
    log(d.id, actor, "confirm", `${path}.confidence`, conf, confirm(conf), at);
    obj.confidence = confirm(conf);
  }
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
    d.id = Math.random().toString(16).slice(2, 14);
    d.part = {
      ...d.part, part_number: f.part_number, revision: f.revision || "A", description: f.description,
      material: f.material || null, quantity: f.quantity ? Number(f.quantity) : null, step_path: `uploads/${f.file.name}`,
    };
    d.geometry.source_file = f.file.name;
    for (const x of [d.routing, d.inspection, d.drawing]) { x.part_number = f.part_number; x.revision = d.part.revision; }
    if (d.part.quantity != null) d.routing.questions = [];
    if (!d.part.material) d.routing.questions.unshift("Material is not given. Times assume 6061-T6; enter the material.");
    d.status = "drafted";
    d.edits = [];
    drafts.set(d.id, d);
    log(d.id, getUser(), "drafted", null, null, f.file.name);
    return { id: d.id };
  },

  async patchOperation(id, seq, patch) {
    await wait(120);
    const d = get(id);
    const op = d.routing.operations.find((o) => o.seq === seq);
    if (!op) throw err(404, `not found: operation ${seq}`);
    editable(d, getUser());
    applyEdit(d, op as unknown as Record<string, unknown>, `routing.operations[${seq}]`, patch, getUser());
    return clone(d);
  },

  async patchCharacteristic(id, charId, patch) {
    await wait(120);
    const d = get(id);
    const c = d.inspection.characteristics.find((x) => x.id === charId);
    if (!c) throw err(404, `not found: characteristic ${charId}`);
    editable(d, getUser());
    applyEdit(d, c as unknown as Record<string, unknown>, `inspection.characteristics[${charId}]`, patch, getUser());
    return clone(d);
  },

  async answer(id, answers) {
    await wait(300);
    const d = get(id);
    if ("quantity" in answers) {
      const q = answers.quantity;
      if (typeof q !== "number" || !Number.isInteger(q) || q < 1) throw err(422, "quantity must be a positive integer");
    }
    editable(d, getUser());
    const at = now();
    for (const [k, v] of Object.entries(answers)) {
      const part = d.part as unknown as Record<string, unknown>;
      if (part[k] === v) continue;
      log(d.id, getUser(), "answer", `part.${k}`, part[k], v, at);
      d.edits.push({ at, by: getUser(), field: `part.${k}`, old: part[k], new: v });
      part[k] = v;
      d.routing.questions = d.routing.questions.filter((q) => questionField(q) !== k);
    }
    log(d.id, getUser(), "redraft", "routing,inspection,drawing", null, { questions: d.routing.questions }, at);
    return clone(d);
  },

  async approve(id, accept) {
    await wait(250);
    const d = get(id);
    const user = getUser();
    if (d.status !== "drafted" && d.status !== "in_review") throw err(409, `cannot approve a draft that is ${d.status}`);
    const refs = acceptableRefs(d);
    const unknown = accept.filter((a) => !refs.includes(a));
    if (unknown.length) throw err(422, `accepted refs are not flagged lines: ${unknown.join(", ")}`);
    if (d.routing.questions.length) throw err(409, "draft has open questions; answer them first");
    const open = refs.filter((r) => !accept.includes(r));
    if (open.length) throw err(409, `draft has flagged lines; edit them or accept them explicitly (${open.join(", ")})`);
    const at = now();
    for (const ref of accept) log(d.id, user, "accept", ref, null, "accepted as drafted", at);
    d.status = "approved";
    d.approved_by = user;
    d.approved_at = at;
    log(d.id, user, "approve", "status", "in_review", "approved", at);
    log(d.id, user, "sign", "content_sha256", null, "3f9c2b7e41d0a85c6e2f1b94d7a03c58e6b1f2a9d4c7e0b3a5f8d2c1e4b7a690", at);
    return clone(d);
  },

  async release(id) {
    await wait(150);
    const d = get(id);
    if (d.status !== "approved") throw err(409, `only an approved draft can be released (draft is ${d.status})`);
    d.status = "releasing";
    log(d.id, getUser(), "release_requested", "status", "approved", "releasing");
    const jobId = Math.random().toString(16).slice(2, 14);
    jobs.set(jobId, { draftId: id, started: Date.now() });
    return { job_id: jobId };
  },

  async getJob(jobId): Promise<JobState> {
    await wait(60);
    const j = jobs.get(jobId);
    if (!j) throw err(404, `not found: ${jobId}`);
    const d = get(j.draftId);
    const total = RELEASE_STEPS.length;
    const step = Math.min(total, Math.floor((Date.now() - j.started) / STEP_MS) + 1);
    const done = Date.now() - j.started >= STEP_MS * total;
    if (!done) return normalizeJob(jobId, { state: "running", step, total, message: RELEASE_STEPS[step - 1], step_labels: RELEASE_STEPS });
    if (d.status !== "released") {
      d.status = "released";
      log(d.id, "system", "released", "status", "releasing", "released");
    }
    const n = d.routing.operations.length;
    return normalizeJob(jobId, {
      state: "done", step: total, total, message: "Released", step_labels: RELEASE_STEPS,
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

  async getAudit(id) {
    await wait(80);
    get(id);
    return clone(audit.get(id) ?? []);
  },

  async getFile(id: string, name: string, kind: "binary" | "text") {
    await wait(100);
    const d = get(id);
    if (name.endsWith(".glb")) return buildSampleGlb() as never;
    if (name.endsWith(".svg")) return sampleSvg(d) as never;
    throw err(404, `${name} not found (${kind})`);
  },
};
