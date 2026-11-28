import type { Confidence, DraftStatus } from "../types";

export function ConfidenceChip(props: { c: Confidence; expanded?: boolean; onToggle?: () => void }) {
  const { c } = props;
  if (c.ready && c.reasons.includes("engineer confirmed")) {
    return (
      <span className="chip ok" title={`Confirmed by the engineer · drafted score ${c.score.toFixed(2)}`}>
        <span className="dot" />Confirmed
      </span>
    );
  }
  if (c.ready) {
    return (
      <span className="chip ok" title={`Ready · score ${c.score.toFixed(2)}`}>
        <span className="dot" />Ready
      </span>
    );
  }
  const tip = [`Flagged · score ${c.score.toFixed(2)}`, ...c.reasons].join("\n");
  return (
    <span
      className="chip warn"
      title={tip}
      role="button"
      tabIndex={-1}
      aria-expanded={props.expanded}
      onClick={(e) => { e.stopPropagation(); props.onToggle?.(); }}
    >
      <span className="dot" />Flagged{c.reasons.length > 0 && <span aria-hidden="true">{props.expanded ? " ▴" : " ▾"}</span>}
    </span>
  );
}

const EST_LABEL: Record<string, string> = { physics: "Phys", history: "Hist", nearest: "Near", model: "Model" };
const EST_ORDER = ["physics", "history", "nearest", "model"];

export function Estimates(props: { e: Record<string, number> }) {
  const keys = Object.keys(props.e).sort((a, b) => {
    const ia = EST_ORDER.indexOf(a), ib = EST_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  if (!keys.length) return <span className="faint">—</span>;
  const title = keys.map((k) => `${k}: ${props.e[k].toFixed(1)} min`).join("\n");
  return (
    <span className="est" title={title}>
      {keys.map((k, i) => (
        <span key={k}>{i > 0 && " · "}<b>{EST_LABEL[k] ?? k}</b>{props.e[k].toFixed(1)}</span>
      ))}
    </span>
  );
}

/**
 * Range bar for a flagged time: the P10-P90 band (from `p10`/`p90` in the
 * estimates when the model supplies them, else the spread of the estimates),
 * a tick per estimate and the drafted value in ink.
 */
export function RangeBar(props: { e: Record<string, number>; value: number }) {
  const { e, value } = props;
  const pts = (["physics", "history", "nearest"] as const).filter((k) => e[k] != null).map((k) => ({ k, v: e[k] }));
  if (pts.length === 0) return <span className="faint">—</span>;
  const vals = pts.map((p) => p.v);
  const lo = e.p10 ?? Math.min(...vals), hi = e.p90 ?? Math.max(...vals);
  const all = [...vals, value, lo, hi];
  const min = Math.min(...all), max = Math.max(...all);
  const pad = (max - min) * 0.12 || Math.max(0.5, max * 0.1);
  const d0 = Math.max(0, min - pad), d1 = max + pad;
  const x = (v: number) => `${((v - d0) / (d1 - d0)) * 100}%`;
  const spread = vals.length > 1 ? ((Math.max(...vals) - Math.min(...vals)) / Math.max(...vals)) * 100 : 0;
  const title = [
    ...pts.map((p) => `${p.k}: ${p.v.toFixed(1)} min`),
    `drafted: ${value.toFixed(1)} min`,
    `${e.p10 != null ? "P10–P90" : "spread"}: ${lo.toFixed(1)}–${hi.toFixed(1)} min`,
  ].join("\n");
  return (
    <span className="rbar-wrap" title={title}>
      <span className="rbar" aria-label={title}>
        <span className="track" />
        <span className="band" style={{ left: x(lo), width: `calc(${x(hi)} - ${x(lo)})` }} />
        {pts.map((p) => <span key={p.k} className={`tick ${p.k[0]}`} style={{ left: x(p.v) }} />)}
        <span className="tick v" style={{ left: x(value) }} />
      </span>
      <span className="rbar-legend">
        {pts.map((p, i) => <i key={p.k} className={p.k[0]}>{i > 0 && " "}{EST_LABEL[p.k][0]}{p.v.toFixed(1)}</i>)}
        {spread > 0 && <span> ±{Math.round(spread / 2)}%</span>}
      </span>
    </span>
  );
}

const STATUS: Record<DraftStatus, { cls: string; label: string }> = {
  drafted: { cls: "neutral", label: "Drafted" },
  in_review: { cls: "accent", label: "In review" },
  approved: { cls: "ok", label: "Approved" },
  releasing: { cls: "accent", label: "Releasing" },
  released: { cls: "ok", label: "Released" },
  failed: { cls: "err", label: "Failed" },
};

export function StatusChip(props: { s: DraftStatus }) {
  const s = STATUS[props.s] ?? { cls: "neutral", label: props.s };
  return <span className={`chip status ${s.cls}`}>{s.label}</span>;
}
