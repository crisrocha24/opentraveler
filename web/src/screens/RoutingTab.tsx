import { useMemo } from "react";
import type { Draft, Operation, OperationPatch } from "../types";
import { ConfidenceChip, Estimates, RangeBar } from "../components/Chips";
import { ReviewTable, type ColSpec } from "../components/ReviewTable";
import { fmtMin } from "../format";

export const opKey = (o: Operation) => `op:${o.seq}`;

export function RoutingTab(props: {
  draft: Draft;
  selectedKey: string | null;
  onSelect: (key: string) => void;
  editingKey: string | null;
  onEditingChange: (key: string | null) => void;
  expanded: Set<string>;
  onToggleExpand: (key: string) => void;
  onPatch: (seq: number, patch: OperationPatch) => Promise<void>;
  onAccept: (key: string) => void;
  hoveredKey: string | null;
  onHover: (key: string | null) => void;
  locked: boolean;
}) {
  const { draft, expanded, onToggleExpand, locked } = props;
  const ops = draft.routing.operations;
  const wcOptions = useMemo(() => [...new Set(ops.map((o) => o.work_center_id))].sort(), [ops]);
  const features = useMemo(() => new Map(draft.geometry.features.map((f) => [f.id, f])), [draft.geometry.features]);

  const columns = useMemo<ColSpec<Operation>[]>(() => [
    { id: "seq", header: "Seq", width: 48, get: (o) => o.seq, render: (o) => <span className="num">{o.seq}</span> },
    {
      id: "work_center_id", header: "Work center", width: 108, get: (o) => o.work_center_id,
      render: (o) => <span className="num">{o.work_center_id}</span>,
      edit: locked ? undefined : { type: "select", options: wcOptions.map((w) => ({ value: w, label: w })) },
    },
    { id: "description", header: "Description", get: (o) => o.description, render: (o) => o.description, edit: locked ? undefined : { type: "text" } },
    {
      id: "setup_min", header: "Setup", unit: "min", align: "r", width: 78, title: "Setup, min", get: (o) => o.setup_min,
      render: (o) => <span className="num">{fmtMin(o.setup_min)}</span>, edit: locked ? undefined : { type: "number" },
    },
    {
      id: "run_min_per_part", header: "Run", unit: "min", align: "r", width: 72, title: "Labor run per part, min", get: (o) => o.run_min_per_part,
      render: (o) => <span className="num">{fmtMin(o.run_min_per_part)}</span>, edit: locked ? undefined : { type: "number" },
    },
    {
      id: "machine_min_per_part", header: "Machine", unit: "min", align: "r", width: 92, title: "Machine time per part, min", get: (o) => o.machine_min_per_part,
      render: (o) => <span className="num">{fmtMin(o.machine_min_per_part)}</span>, edit: locked ? undefined : { type: "number" },
    },
    {
      id: "estimates", header: "Estimates", unit: "min", width: 214, title: "Independent machine-time estimates: physics, shop history, nearest past part",
      get: (o) => o.confidence.estimates,
      render: (o) => (o.confidence.ready
        ? <Estimates e={o.confidence.estimates} />
        : <RangeBar e={o.confidence.estimates} value={o.machine_min_per_part > 0 ? o.machine_min_per_part : o.run_min_per_part} />),
    },
    {
      id: "conf", header: "Status", width: 92, get: (o) => o.confidence.ready,
      render: (o) => <ConfidenceChip c={o.confidence} expanded={expanded.has(opKey(o))} onToggle={() => onToggleExpand(opKey(o))} />,
    },
  ], [wcOptions, expanded, onToggleExpand, locked]);

  const totals = ops.reduce((a, o) => ({ setup: a.setup + o.setup_min, run: a.run + o.run_min_per_part, mach: a.mach + o.machine_min_per_part }), { setup: 0, run: 0, mach: 0 });

  return (
    <>
      <div className="tabbody">
        <ReviewTable
          rows={ops}
          rowKey={opKey}
          columns={columns}
          selectedKey={props.selectedKey}
          onSelect={props.onSelect}
          editingKey={props.editingKey}
          onEditingChange={props.onEditingChange}
          onCommit={(o, patch) => props.onPatch(o.seq, patch as OperationPatch)}
          flagged={(o) => !o.confidence.ready}
          expanded={expanded}
          hoveredKey={props.hoveredKey}
          onHover={props.onHover}
          empty="No operations."
          detail={(o) => (
            <div className="detail-grid">
              {!o.confidence.ready && o.confidence.reasons.length > 0 && (
                <div className="grow">
                  <div className="muted" style={{ marginBottom: 2 }}>Flagged because</div>
                  <ul className="reasons">{o.confidence.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
                </div>
              )}
              <div>
                <div className="muted">Features</div>
                <div className="num">{o.feature_ids.length ? o.feature_ids.map((f) => `${f} ${features.get(f)?.kind ?? ""}`).join(", ") : "—"}</div>
              </div>
              <div>
                <div className="muted">Checks</div>
                <div className="num">{o.inspection_characteristic_ids.join(", ") || "—"}</div>
              </div>
              <div>
                <div className="muted">Score</div>
                <div className="num">{o.confidence.score.toFixed(2)}</div>
              </div>
              {!o.confidence.ready && !locked && (
                <div style={{ alignSelf: "center" }}>
                  <button className="btn small" onClick={(e) => { e.stopPropagation(); props.onAccept(opKey(o)); }}>
                    Accept line <kbd>a</kbd>
                  </button>
                </div>
              )}
            </div>
          )}
        />
      </div>
      <div className="tabfoot">
        <span>{ops.length} operations</span>
        <span>Setup <span className="num">{fmtMin(totals.setup)}</span> min</span>
        <span>Run <span className="num">{fmtMin(totals.run)}</span> min/part</span>
        <span>Machine <span className="num">{fmtMin(totals.mach)}</span> min/part</span>
        {draft.part.quantity ? (
          <span>At lot {draft.part.quantity}: <span className="num">{fmtMin(totals.setup / draft.part.quantity + totals.run)}</span> labor min/part</span>
        ) : <span>Lot size not set</span>}
      </div>
    </>
  );
}
