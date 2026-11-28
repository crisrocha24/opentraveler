// Sample drafts for VITE_MOCK=1. A 6061 bracket, 120 x 80 x 25 mm, with a
// 10 mm step, four through holes, a pocket and a tapped side hole.
// Face ids match the GLB built in glb.ts.

import type { Characteristic, Confidence, Draft, Operation, SamplingRule } from "../types";

const ok = (score: number, estimates: Record<string, number> = {}): Confidence =>
  ({ score, ready: true, reasons: [], estimates });
const flag = (score: number, reasons: string[], estimates: Record<string, number> = {}): Confidence =>
  ({ score, ready: false, reasons, estimates });

const op = (
  seq: number, wc: string, proc: string, description: string,
  setup: number, run: number, machine: number, features: string[], chars: string[], confidence: Confidence,
): Operation => ({
  seq, work_center_id: wc, process_id: proc, description,
  setup_min: setup, run_min_per_part: run, machine_min_per_part: machine,
  feature_ids: features, inspection_characteristic_ids: chars, confidence,
});

const ch = (
  id: string, feature: string | null, description: string, nominal: number, plus: number, minus: number,
  gauge: string, sampling: SamplingRule, opSeq: number, confidence: Confidence, critical = false,
  unit: "mm" | "deg" = "mm",
): Characteristic => ({
  id, feature_id: feature, description, nominal, plus, minus, unit, gauge, sampling,
  operation_seq: opSeq, critical, confidence,
});

export function sampleDraft(): Draft {
  const operations: Operation[] = [
    op(10, "SAW-01", "PRC-SAW", "Saw plate stock 125 x 85 x 28", 5, 1.2, 0.9, [], [],
      ok(0.97, { physics: 0.9, history: 1.0, nearest: 0.9 })),
    op(20, "VMC-01", "PRC-MILL", "Setup 1, top: face to 25.00, profile 120 x 80, mill step, drill 4 holes", 45, 3.0, 14.6,
      ["F001", "F002", "F003", "F004", "F005"], ["C001", "C002", "C003", "C004", "C005", "C006", "C009"],
      ok(0.92, { physics: 14.2, history: 15.1, nearest: 14.8 })),
    op(30, "VMC-01", "PRC-MILL", "Setup 1, top: rough and finish pocket 40 x 24 x 6, R3 corners", 0, 1.0, 7.9,
      ["F006"], ["C007", "C008"],
      flag(0.58, [
        "Estimates disagree by 38% (physics 6.8, history 9.4 min).",
        "R3 corners need a 6 mm end mill; no history for this tool in 6061 pockets deeper than 5 mm.",
      ], { physics: 6.8, history: 9.4, nearest: 8.1 })),
    op(40, "VMC-01", "PRC-MILL", "Setup 2, +X side: drill 5.0 and tap M6x1.0 x 12 deep", 20, 1.5, 2.2,
      ["F007"], ["C010"], ok(0.88, { physics: 2.1, history: 2.4, nearest: 2.2 })),
    op(50, "DEB-01", "PRC-DEBURR", "Deburr all edges, break sharp edges 0.2-0.4", 0, 3.5, 0, [], [],
      ok(0.95, { history: 3.5, nearest: 3.0 })),
    op(60, "QC-01", "PRC-INSPECT", "Final inspection per plan", 5, 6.0, 0, [], [],
      ok(0.91, { history: 6.0, nearest: 5.5 })),
  ];

  const characteristics: Characteristic[] = [
    ch("C001", "F001", "Overall length 120.00", 120, 0.1, 0.1, "caliper", { kind: "first_last" }, 20, ok(0.96)),
    ch("C002", "F001", "Overall width 80.00", 80, 0.1, 0.1, "caliper", { kind: "first_last" }, 20, ok(0.96)),
    ch("C003", "F002", "Overall height 25.00", 25, 0.05, 0.05, "height gauge", { kind: "first_last" }, 20, ok(0.94)),
    ch("C004", "F003", "Step height 15.00", 15, 0.05, 0.05, "height gauge", { kind: "every_n", n: 5 }, 20, ok(0.93)),
    ch("C005", "F004", "Hole dia 8.50 (2x)", 8.5, 0.1, 0, "pin gauge", { kind: "all" }, 20, ok(0.95), true),
    ch("C006", "F005", "Hole dia 6.60 (2x)", 6.6, 0.1, 0, "pin gauge", { kind: "every_n", n: 5 }, 20, ok(0.95)),
    ch("C007", "F006", "Pocket depth 6.00", 6, 0.02, 0.02, "depth micrometer", { kind: "all" }, 30,
      flag(0.52, [
        "Tolerance ±0.02 comes from the default table, not PMI or a drawing.",
        "±0.02 on a milled pocket floor is tighter than the shop's proven capability (±0.03).",
      ])),
    ch("C008", "F006", "Pocket width 24.00", 24, 0.05, 0.05, "caliper", { kind: "every_n", n: 5 }, 30, ok(0.9)),
    ch("C009", "F005", "Hole position X 30.00 from datum A", 30, 0.05, 0.05, "CMM", { kind: "first_last" }, 20, ok(0.89)),
    ch("C010", "F007", "Thread M6x1.0-6H, depth 12", 12, 0.5, 0, "thread gauge", { kind: "all" }, 40,
      flag(0.47, [
        "No thread in the STEP PMI; M6x1.0 inferred from the 5.0 mm tap drill.",
        "Thread depth assumed 12 mm (2 x D). Confirm thread size and depth.",
      ])),
  ];

  return {
    id: "d-20417b",
    part: {
      part_number: "BRK-20417", revision: "B", description: "Bracket, sensor arm",
      material: "6061-T6", quantity: null, finish: "Clear anodize", step_path: "uploads/BRK-20417_B.step",
    },
    geometry: {
      source_file: "BRK-20417_B.step", units: "mm",
      bbox: { min: { x: 0, y: 0, z: 0 }, max: { x: 120, y: 80, z: 25 } },
      volume_mm3: 189_270, surface_area_mm2: 34_640, face_count: 17,
      is_rotational: false, is_sheet_metal: false, sheet_thickness_mm: null,
      stock: "plate", stock_size_mm: [125, 85, 28], removed_volume_mm3: 108_230,
      has_pmi: false, glb_path: "out/d-20417b/model.glb",
      features: [
        { id: "F001", kind: "outer_profile", face_ids: [2, 3, 4, 5, 7, 8, 9], params: { length: 120, width: 80 } },
        { id: "F002", kind: "planar_face", face_ids: [6], params: { length: 120, width: 50 } },
        { id: "F003", kind: "step", face_ids: [1, 10], params: { width: 30, depth: 10 } },
        { id: "F004", kind: "through_hole", face_ids: [11, 12], params: { diameter: 8.5, depth: 15 }, axis: { x: 0, y: 0, z: -1 } },
        { id: "F005", kind: "through_hole", face_ids: [13, 14], params: { diameter: 6.6, depth: 25 }, axis: { x: 0, y: 0, z: -1 } },
        { id: "F006", kind: "pocket", face_ids: [15], params: { length: 40, width: 24, depth: 6, radius: 3 }, axis: { x: 0, y: 0, z: -1 } },
        { id: "F007", kind: "threaded_hole", face_ids: [16], params: { diameter: 6, depth: 12, pitch: 1 }, axis: { x: -1, y: 0, z: 0 } },
      ],
    },
    routing: {
      part_number: "BRK-20417", revision: "B", operations,
      questions: ["Typical lot size is not given. Setup is amortised over 25 pcs; enter the lot size."],
    },
    inspection: { part_number: "BRK-20417", revision: "B", characteristics },
    drawing: {
      part_number: "BRK-20417", revision: "B", sheet: "A3", views: ["front", "top", "right", "iso"],
      dimensions: characteristics.map((c, i) => ({
        characteristic_id: c.id, view: i === 9 ? "right" : i < 2 || i === 4 || i === 5 || i === 7 || i === 8 ? "top" : "front",
        text: c.description, balloon: i + 1,
      })),
      svg_path: "out/d-20417b/drawing.svg", pdf_path: "out/d-20417b/drawing.pdf", dxf_path: "out/d-20417b/drawing.dxf",
      checks: { all_characteristics_dimensioned: true, title_block_complete: true, views_fit_sheet: true },
      confidence: ok(0.9),
    },
    status: "in_review",
    approved_by: null,
    approved_at: null,
    edits: [
      { at: "2026-11-26T15:02:11Z", by: "system", action: "drafted", target: "draft", detail: "Draft created from BRK-20417_B.step" },
      { at: "2026-11-27T08:41:37Z", by: "engineer", action: "edit", target: "op 50", field: "run_min_per_part", old: 2.5, new: 3.5 },
    ],
  };
}

/** Other rows for the parts list, derived from the sample with all lines ready. */
export function otherDrafts(): Draft[] {
  const mk = (id: string, pn: string, rev: string, desc: string, status: Draft["status"], at: string, flagged = 0): Draft => {
    const d = sampleDraft();
    d.id = id;
    d.part = { ...d.part, part_number: pn, revision: rev, description: desc, quantity: 50 };
    d.routing = { ...d.routing, part_number: pn, revision: rev, questions: [] };
    d.inspection.part_number = pn; d.inspection.revision = rev;
    d.drawing.part_number = pn; d.drawing.revision = rev;
    let left = flagged;
    for (const o of d.routing.operations) { if (left > 0 && !o.confidence.ready) { left--; continue; } o.confidence = { ...o.confidence, ready: true, reasons: [] }; }
    for (const c of d.inspection.characteristics) { if (left > 0 && !c.confidence.ready) { left--; continue; } c.confidence = { ...c.confidence, ready: true, reasons: [] }; }
    d.status = status;
    d.edits = [{ at, by: "system", action: "drafted", target: "draft", detail: `Draft created from ${pn}_${rev}.step` }];
    if (status === "approved" || status === "released") { d.approved_by = "engineer"; d.approved_at = at; }
    return d;
  };
  return [
    mk("d-31180a", "PLT-31180", "A", "Plate, motor mount", "released", "2026-11-24T13:20:00Z"),
    mk("d-20331c", "SHF-20331", "C", "Spacer block", "approved", "2026-11-25T10:05:00Z"),
    mk("d-22290a", "HSG-22290", "A", "Cover, junction box", "drafted", "2026-11-27T07:12:00Z", 2),
  ];
}
