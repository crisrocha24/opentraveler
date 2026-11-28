import { useMemo } from "react";
import type { Characteristic, CharacteristicPatch, Draft } from "../types";
import { ConfidenceChip } from "../components/Chips";
import { ReviewTable, type ColSpec } from "../components/ReviewTable";
import { fmt, fmtSampling, fmtTol } from "../format";

export const charKey = (c: Characteristic) => `char:${c.id}`;

const GAUGES = ["caliper", "micrometer", "depth micrometer", "pin gauge", "bore gauge", "height gauge", "thread gauge", "CMM", "visual"];

export function InspectionTab(props: {
  draft: Draft;
  selectedKey: string | null;
  onSelect: (key: string) => void;
  editingKey: string | null;
  onEditingChange: (key: string | null) => void;
  expanded: Set<string>;
  onToggleExpand: (key: string) => void;
  onPatch: (id: string, patch: CharacteristicPatch) => Promise<void>;
  onAccept: (key: string) => void;
  hoveredKey: string | null;
  onHover: (key: string | null) => void;
  locked: boolean;
}) {
  const { draft, expanded, onToggleExpand, locked } = props;
  const chars = draft.inspection.characteristics;
  const balloons = useMemo(() => {
    const m = new Map<string, number>();
    for (const d of draft.drawing.dimensions) if (d.characteristic_id && d.balloon != null) m.set(d.characteristic_id, d.balloon);
    return m;
  }, [draft.drawing.dimensions]);
  const opOptions = useMemo(
    () => [{ value: "", label: "—" }, ...draft.routing.operations.map((o) => ({ value: String(o.seq), label: `${o.seq} ${o.work_center_id}` }))],
    [draft.routing.operations],
  );
  const gaugeOptions = useMemo(() => {
    const all = new Set([...GAUGES, ...chars.map((c) => c.gauge)]);
    return [...all].map((g) => ({ value: g, label: g }));
  }, [chars]);

  const columns = useMemo<ColSpec<Characteristic>[]>(() => [
    {
      id: "balloon", header: "#", width: 40, get: (c) => balloons.get(c.id),
      render: (c) => <span className="num" title={c.id}>{balloons.get(c.id) ?? "—"}</span>,
    },
    {
      id: "description", header: "Description", get: (c) => c.description,
      render: (c) => <>{c.description}{c.critical && <span className="chip err" style={{ marginLeft: 6, height: 17 }} title="Critical characteristic">CC</span>}</>,
      edit: locked ? undefined : { type: "text" },
    },
    {
      id: "nominal", header: "Nominal", unit: "mm", align: "r", width: 96, get: (c) => c.nominal,
      render: (c) => <span className="num">{fmt(c.nominal, c.unit === "deg" ? 1 : 2)}{c.unit === "deg" ? "°" : ""}</span>,
      edit: locked ? undefined : { type: "number" },
    },
    {
      id: "plus", header: "+", align: "r", width: 60, title: "Upper tolerance", get: (c) => c.plus,
      render: (c) => <span className="num">{fmt(c.plus, 3).replace(/0$/, "")}</span>, edit: locked ? undefined : { type: "number" },
    },
    {
      id: "minus", header: "−", align: "r", width: 60, title: "Lower tolerance (positive number, applied as nominal − minus)", get: (c) => c.minus,
      render: (c) => <span className="num" title={fmtTol(c.plus, c.minus, 3)}>{fmt(c.minus, 3).replace(/0$/, "")}</span>,
      edit: locked ? undefined : { type: "number" },
    },
    {
      id: "gauge", header: "Gauge", width: 128, get: (c) => c.gauge, render: (c) => c.gauge,
      edit: locked ? undefined : { type: "select", options: gaugeOptions },
    },
    {
      id: "sampling", header: "Sampling", width: 128, get: (c) => c.sampling, render: (c) => fmtSampling(c.sampling),
      edit: locked ? undefined : { type: "sampling" },
    },
    {
      id: "operation_seq", header: "Op", width: 86, get: (c) => (c.operation_seq == null ? "" : String(c.operation_seq)),
      render: (c) => <span className="num">{c.operation_seq ?? "—"}</span>,
      edit: locked ? undefined : { type: "select", options: opOptions, numeric: true },
    },
    {
      id: "conf", header: "Status", width: 92, get: (c) => c.confidence.ready,
      render: (c) => <ConfidenceChip c={c.confidence} expanded={expanded.has(charKey(c))} onToggle={() => onToggleExpand(charKey(c))} />,
    },
  ], [balloons, gaugeOptions, opOptions, expanded, onToggleExpand, locked]);

  return (
    <>
      <div className="tabbody">
        <ReviewTable
          rows={chars}
          rowKey={charKey}
          columns={columns}
          selectedKey={props.selectedKey}
          onSelect={props.onSelect}
          editingKey={props.editingKey}
          onEditingChange={props.onEditingChange}
          onCommit={(c, patch) => {
            const p = { ...patch } as CharacteristicPatch & Record<string, unknown>;
            if ("operation_seq" in p) p.operation_seq = p.operation_seq == null ? null : Number(p.operation_seq);
            return props.onPatch(c.id, p);
          }}
          flagged={(c) => !c.confidence.ready}
          expanded={expanded}
          hoveredKey={props.hoveredKey}
          onHover={props.onHover}
          empty="No characteristics."
          detail={(c) => (
            <div className="detail-grid">
              {!c.confidence.ready && c.confidence.reasons.length > 0 && (
                <div className="grow">
                  <div className="muted" style={{ marginBottom: 2 }}>Flagged because</div>
                  <ul className="reasons">{c.confidence.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
                </div>
              )}
              <div><div className="muted">Id</div><div className="num">{c.id}</div></div>
              <div><div className="muted">Feature</div><div className="num">{c.feature_id ?? "—"}</div></div>
              <div><div className="muted">Limits</div><div className="num">{fmt(c.nominal - c.minus, 3)} – {fmt(c.nominal + c.plus, 3)}</div></div>
              <div><div className="muted">Score</div><div className="num">{c.confidence.score.toFixed(2)}</div></div>
              {!c.confidence.ready && !locked && (
                <div style={{ alignSelf: "center" }}>
                  <button className="btn small" onClick={(e) => { e.stopPropagation(); props.onAccept(charKey(c)); }}>
                    Accept line <kbd>a</kbd>
                  </button>
                </div>
              )}
            </div>
          )}
        />
      </div>
      <div className="tabfoot">
        <span>{chars.length} characteristics</span>
        <span>{chars.filter((c) => c.critical).length} critical</span>
        <span>{draft.geometry.has_pmi ? "Tolerances from PMI where present" : "No PMI in model; tolerances from defaults unless edited"}</span>
      </div>
    </>
  );
}
