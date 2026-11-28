import type { Draft } from "./types";

export type LineRef = { kind: "op"; seq: number } | { kind: "char"; id: string };

export const lineKey = (l: LineRef) => (l.kind === "op" ? `op:${l.seq}` : `char:${l.id}`);

/** Flagged review lines, in review order: routing first, then inspection. */
export function flaggedLines(d: Draft): LineRef[] {
  const out: LineRef[] = [];
  for (const op of d.routing.operations) if (!op.confidence.ready) out.push({ kind: "op", seq: op.seq });
  for (const c of d.inspection.characteristics) if (!c.confidence.ready) out.push({ kind: "char", id: c.id });
  return out;
}

export function countFlags(d: Draft) {
  const ops = d.routing.operations.filter((o) => !o.confidence.ready).length;
  const chars = d.inspection.characteristics.filter((c) => !c.confidence.ready).length;
  const drawing = d.drawing.confidence.ready ? 0 : 1;
  const questions = d.routing.questions.length;
  return { ops, chars, drawing, questions, total: ops + chars + drawing };
}

/** Face ids to highlight for a selected line. */
export function facesFor(d: Draft, l: LineRef | null): number[] {
  if (!l) return [];
  const byId = new Map(d.geometry.features.map((f) => [f.id, f]));
  let fids: string[] = [];
  if (l.kind === "op") {
    const op = d.routing.operations.find((o) => o.seq === l.seq);
    fids = op?.feature_ids ?? [];
  } else {
    const c = d.inspection.characteristics.find((x) => x.id === l.id);
    fids = c?.feature_id ? [c.feature_id] : [];
  }
  return fids.flatMap((id) => byId.get(id)?.face_ids ?? []);
}
