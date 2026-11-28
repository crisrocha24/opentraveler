// In-memory backend for VITE_MOCK=1. Same Api interface and the same rules as
// src/mfgr/api: an edit (or an empty PATCH) confirms the line, approval needs
// every flag edited or explicitly accepted and no open questions, edits after
// approval revoke it. Small delays keep loading states visible.

import type { Api } from "../api";
import { getUser, normalizeJob, summarize } from "../api";
import type { AuditRow, Confidence, Draft, JobState } from "../types";
import { acceptableRefs, questionField } from "../flags";
import { HERO, SCRIPT, draftId, heroDraft, heroFiles, heroFolders, heroRedraft } from "./sample";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const now = () => new Date().toISOString();

const drafts = new Map<string, Draft>();
const folder = new Map<string, string>(); // draft id -> hero folder (files)
const updated = new Map<string, string>();
const audit = new Map<string, AuditRow[]>();
let auditSeq = 0;

function log(id: string, actor: string, action: string, field: string | null, old: unknown, nw: unknown, at = now()) {
  const rows = audit.get(id) ?? [];
  rows.push({ seq: ++auditSeq, draft_id: id, at, actor, action, field, old, new: nw });
  audit.set(id, rows);
  updated.set(id, at);
}

const confirm = (c: Confidence): Confidence => ({ ...c, ready: true, reasons: ["engineer confirmed"] });
const minus = (iso: string, min: number) => new Date(new Date(iso).getTime() - min * 60_000).toISOString();

/** Seed: every hero part, with the review state from SCRIPT. */
for (const f of heroFolders) {
  const d = heroDraft(f);
  const s = SCRIPT[f] ?? { stage: "drafted" as const, at: "2026-11-20T09:00:00Z" };
  d.id = draftId(d);
  folder.set(d.id, f);
  const t0 = minus(s.at, 240);
  log(d.id, "system", "drafted", null, null, `${d.geometry.source_file}: ${d.geometry.features.length} features, ${d.routing.operations.length} operations, ${d.inspection.characteristics.length} characteristics`, t0);
  d.status = "drafted";
  if (s.stage !== "drafted") {
    d.status = "in_review";
    // lines the engineer has already been through
    // In review: the engineer has been through most of the inspection plan; the
    // routing waits for the open questions. Approved and released: everything.
    const review = s.stage === "in_review";
    const keep = review ? (s.keepFlags ?? 4) : 0;
    const flaggedOps = d.routing.operations.filter((o) => !o.confidence.ready);
    const flaggedChars = d.inspection.characteristics.filter((c) => !c.confidence.ready);
    const keepOps = new Set(review ? flaggedOps.map((o) => o.seq) : []);
    const critical = flaggedChars.filter((c) => c.critical);
    const keepChars = new Set([...critical, ...flaggedChars].slice(0, keep).map((c) => c.id));
    let k = 0;
    for (const o of flaggedOps) {
      if (keepOps.has(o.seq)) continue;
      const at = minus(s.at, 200 - (k++ % 180));
      log(d.id, "engineer", "confirm", `routing.operations[${o.seq}].confidence`, o.confidence, confirm(o.confidence), at);
      o.confidence = confirm(o.confidence);
    }
    for (const c of flaggedChars) {
      if (keepChars.has(c.id)) continue;
      const at = minus(s.at, 200 - (k++ % 180));
      log(d.id, "engineer", "confirm", `inspection.characteristics[${c.id}].confidence`, c.confidence, confirm(c.confidence), at);
      c.confidence = confirm(c.confidence);
    }
    if (!d.drawing.confidence.ready && s.stage !== "in_review") d.drawing.confidence = confirm(d.drawing.confidence);
    if (s.stage === "in_review" && f !== HERO) {
      for (const q of d.routing.questions.slice(1)) log(d.id, "engineer", "answer", "question", q, "resolved", minus(s.at, 30));
      d.routing.questions = d.routing.questions.slice(0, 1);
    }
  }
  if (s.stage === "approved" || s.stage === "released") {
    for (const q of d.routing.questions) log(d.id, "engineer", "answer", "question", q, "resolved", minus(s.at, 20));
    d.routing.questions = [];
    d.status = "approved";
    d.approved_by = "engineer";
    d.approved_at = minus(s.at, 10);
    log(d.id, "engineer", "approve", "status", "in_review", "approved", d.approved_at);
    log(d.id, "engineer", "sign", "content_sha256", null, "3f9c2b7e41d0a85c6e2f1b94d7a03c58e6b1f2a9d4c7e0b3a5f8d2c1e4b7a690", d.approved_at);
  }
  if (s.stage === "released") {
    d.status = "released";
    log(d.id, "engineer", "release_requested", "status", "approved", "releasing", minus(s.at, 2));
    log(d.id, "system", "released", "status", "releasing", "released", s.at);
  }
  updated.set(d.id, s.at);
  drafts.set(d.id, d);
}

const RELEASE_STEPS = ["Part", "Make method", "Operations", "Inspection plan", "Activate", "Read-back"];

interface MockJob { draftId: string; started: number }
const jobs = new Map<string, MockJob>();
const STEP_MS = 620;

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

function summary(d: Draft) {
  const s = summarize(d as unknown as Record<string, unknown>);
  s.updated_at = updated.get(d.id) ?? s.updated_at;
  const f = folder.get(d.id);
  s.thumb = f ? heroFiles[f].thumb : null;
  return s;
}

export const mockApi: Api = {
  async listDrafts() {
    await wait(420);
    return [...drafts.values()].map(summary).sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""));
  },

  async getDraft(id) {
    await wait(220);
    return clone(get(id));
  },

  async uploadPart(f) {
    await wait(900);
    const src = "quad_motor_mount";
    const d = heroDraft(src);
    d.id = Math.random().toString(16).slice(2, 14);
    folder.set(d.id, src);
    d.part = {
      ...d.part, part_number: f.part_number, revision: f.revision || "A", description: f.description,
      material: f.material || null, quantity: f.quantity ? Number(f.quantity) : null, step_path: `uploads/${f.file.name}`,
    };
    d.geometry.source_file = f.file.name;
    for (const x of [d.routing, d.inspection, d.drawing]) { x.part_number = f.part_number; x.revision = d.part.revision; }
    if (d.part.quantity != null) d.routing.questions = d.routing.questions.filter((q) => questionField(q) !== "quantity");
    if (!d.part.material) d.routing.questions.unshift("Material not given: choose one of AL6061-T6, AL7075-T6, SS304, CS1018, AS4140, A36, POM.");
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
    const qty = answers.quantity;
    if (typeof qty === "number") {
      const red = await heroRedraft(folder.get(d.id) ?? "", qty);
      if (red) {
        // the pipeline's own re-draft at this lot size; lines the engineer
        // already confirmed stay confirmed
        const okOps = new Set(d.routing.operations.filter((o) => o.confidence.reasons[0] === "engineer confirmed").map((o) => o.seq));
        const okChars = new Set(d.inspection.characteristics.filter((c) => c.confidence.reasons[0] === "engineer confirmed").map((c) => c.id));
        for (const o of red.routing.operations) if (okOps.has(o.seq) && !o.confidence.ready) o.confidence = confirm(o.confidence);
        for (const c of red.inspection.characteristics) if (okChars.has(c.id) && !c.confidence.ready) c.confidence = confirm(c.confidence);
        red.routing.questions = red.routing.questions.filter((q) => d.routing.questions.includes(q));
        d.routing = red.routing;
        d.inspection = red.inspection;
      } else {
        const note = "Sample data: no re-draft at this lot size; times unchanged.";
        for (const x of [...d.routing.operations, ...d.inspection.characteristics]) {
          if (x.confidence.ready) continue;
          x.confidence = { ...x.confidence, reasons: [...x.confidence.reasons.filter((r) => !/lot quantity/i.test(r)), note] };
        }
      }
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
    const hex = (seed: number, len = 6) => ((seed * 2654435761) >>> 0).toString(16).padStart(8, "0").slice(0, len);
    const base = [...d.part.part_number].reduce((a, ch) => a * 31 + ch.charCodeAt(0), 7);
    return normalizeJob(jobId, {
      state: "done", step: total, total, message: "Released", step_labels: RELEASE_STEPS,
      result: {
        draft_id: d.id, ok: true,
        carbon_item_id: `itm_${d.part.part_number.replace(/\W/g, "").toLowerCase()}_${d.part.revision.toLowerCase()}`,
        carbon_make_method_id: `mm_${hex(base + 1)}`,
        carbon_operation_ids: Array.from({ length: n }, (_, i) => `op_${hex(base + 100 + i, 5)}`),
        carbon_inspection_plan_id: `ip_${hex(base + 2)}`,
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
    get(id);
    const f = heroFiles[folder.get(id) ?? HERO];
    if (name.endsWith(".glb")) return (await (await fetch(f.glb)).arrayBuffer()) as never;
    if (name.endsWith(".svg")) return (await f.svg()) as never;
    throw err(404, `${name} not found (${kind})`);
  },
};
