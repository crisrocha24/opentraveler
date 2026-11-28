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
