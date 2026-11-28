import { useState } from "react";
import type { Draft } from "../types";

function Question(props: { q: string; onAnswer: (a: string) => Promise<void>; locked: boolean }) {
  const [v, setV] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="q">
      <p>{props.q}</p>
      <form onSubmit={async (e) => {
        e.preventDefault();
        if (!v.trim()) return;
        setBusy(true);
        try { await props.onAnswer(v.trim()); } finally { setBusy(false); }
      }}>
        <input value={v} onChange={(e) => setV(e.target.value)} placeholder="Answer" disabled={busy || props.locked}
          onKeyDown={(e) => { if (e.key === "Escape") (e.target as HTMLInputElement).blur(); e.stopPropagation(); }} />
        <button className="btn primary" disabled={busy || !v.trim() || props.locked}>Save</button>
      </form>
    </div>
  );
}

export function QuestionsTab(props: { draft: Draft; onAnswer: (q: string, a: string) => Promise<void>; locked: boolean }) {
  const { draft } = props;
  const qs = draft.routing.questions;
  const p = draft.part;
  const g = draft.geometry;
  const size = g.bbox ? [g.bbox.max.x - g.bbox.min.x, g.bbox.max.y - g.bbox.min.y, g.bbox.max.z - g.bbox.min.z] : null;
  return (
    <div className="tabbody">
      <div className="qlist">
        {qs.length === 0 && <div className="muted">No open questions.</div>}
        {qs.map((q) => <Question key={q} q={q} locked={props.locked} onAnswer={(a) => props.onAnswer(q, a)} />)}
      </div>
      <dl className="facts">
        <dt>Part</dt><dd>{p.part_number} rev {p.revision}</dd>
        <dt>Description</dt><dd>{p.description || "—"}</dd>
        <dt>Material</dt><dd>{p.material ?? <span className="faint">not given</span>}</dd>
        <dt>Lot size</dt><dd>{p.quantity ?? <span className="faint">not given</span>}</dd>
        <dt>Finish</dt><dd>{p.finish ?? "—"}</dd>
        <dt>Source file</dt><dd className="num">{g.source_file}</dd>
        {size && <><dt>Size</dt><dd className="num">{size.map((n) => n.toFixed(1)).join(" × ")} mm</dd></>}
        <dt>Stock</dt><dd className="num">{g.stock} {g.stock_size_mm.map((n) => n.toFixed(0)).join(" × ")} mm</dd>
        <dt>Volume</dt><dd className="num">{(g.volume_mm3 / 1000).toFixed(1)} cm³ (removed {(g.removed_volume_mm3 / 1000).toFixed(1)} cm³)</dd>
        <dt>Faces / features</dt><dd className="num">{g.face_count} / {g.features.length}</dd>
        <dt>PMI</dt><dd>{g.has_pmi ? "yes" : "no"}</dd>
      </dl>
    </div>
  );
}
