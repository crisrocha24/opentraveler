import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Draft, JobState } from "../types";
import { acceptableRefs, type LineRef } from "../flags";
import { Dialog } from "../components/Dialog";

export function ShortcutsDialog(props: { onClose: () => void }) {
  const rows: [string, string][] = [
    ["j", "Next flagged line"],
    ["k", "Previous flagged line"],
    ["↓ / ↑", "Next / previous line in the current table"],
    ["Enter", "Edit the selected line (Enter again saves)"],
    ["Esc", "Cancel edit, clear selection, close dialog"],
    ["a", "Accept the selected flagged line"],
    ["s", "Setup view: the part as it sits for each machining setup"],
    ["← / →", "Previous / next setup (in setup view)"],
    ["1 – 5", "Routing, Inspection, Drawing, Questions, History"],
    ["?", "This list"],
  ];
  return (
    <Dialog title="Keyboard shortcuts" onClose={props.onClose}>
      <table className="keys">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}><td>{k.split(" ").map((p, i) => (p === "/" || p === "–" ? <span key={i}> {p} </span> : <kbd key={i}>{p}</kbd>))}</td><td>{v}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="muted" style={{ marginBottom: 0 }}>Double-click a cell to edit that row. Hover a row, a face or a balloon to see the linked items; click to select.</p>
    </Dialog>
  );
}

function describe(d: Draft, l: LineRef): { label: string; reasons: string[] } {
  if (l.kind === "op") {
    const o = d.routing.operations.find((x) => x.seq === l.seq)!;
    return { label: `Op ${o.seq} ${o.work_center_id} — ${o.description}`, reasons: o.confidence.reasons };
  }
  const c = d.inspection.characteristics.find((x) => x.id === l.id)!;
  return { label: `${c.id} — ${c.description}`, reasons: c.confidence.reasons };
}

export function ApproveDialog(props: {
  draft: Draft;
  flagged: LineRef[];
  reviewer: string;
  onClose: () => void;
  onApprove: (accept: string[]) => Promise<void>;
}) {
  const { draft, flagged } = props;
  const questions = draft.routing.questions;
  const drawingFlag = !draft.drawing.confidence.ready;
  const needsAccept = flagged.length > 0 || drawingFlag;
  const blocked = questions.length > 0; // questions cannot be accepted, only answered
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);

  return (
    <Dialog
      title={needsAccept ? "Approve with flagged lines" : "Approve draft"}
      onClose={props.onClose}
      wide={needsAccept}
      footer={<>
        <button className="btn" onClick={props.onClose}>Cancel</button>
        <button className="btn primary" disabled={busy || blocked || (needsAccept && !ack)}
          onClick={async () => { setBusy(true); try { await props.onApprove(acceptableRefs(draft)); } finally { setBusy(false); } }}>
          {needsAccept ? "Accept flagged and approve" : "Approve"}
        </button>
      </>}
    >
      <p style={{ marginTop: 0 }}>
        {draft.part.part_number} rev {draft.part.revision}: {draft.routing.operations.length} operations, {draft.inspection.characteristics.length} characteristics.
        Approved by <b>{props.reviewer}</b>. The approval is signed with a hash of the draft; any later edit revokes it.
      </p>
      {blocked && (
        <div className="err-box">
          Answer the open question{questions.length > 1 ? "s" : ""} on the Questions tab first. Questions cannot be accepted as drafted.
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{questions.map((q) => <li key={q}>{q}</li>)}</ul>
        </div>
      )}
      {needsAccept && (
        <>
          <div className="warn-box">These items are still flagged. Approving records that you accept them as drafted.</div>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {flagged.map((l, i) => {
              const d = describe(draft, l);
              return (
                <li key={i} style={{ marginBottom: 6 }}>
                  {d.label}
                  {d.reasons.length > 0 && <ul className="reasons" style={{ fontSize: 12 }}>{d.reasons.map((r, j) => <li key={j}>{r}</li>)}</ul>}
                </li>
              );
            })}
            {drawingFlag && <li style={{ marginBottom: 6 }}>Drawing<ul className="reasons" style={{ fontSize: 12 }}>{draft.drawing.confidence.reasons.map((r, j) => <li key={j}>{r}</li>)}</ul></li>}
          </ul>
          <label className="check">
            <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            <span>I reviewed the flagged items and accept them as drafted.</span>
          </label>
        </>
      )}
    </Dialog>
  );
}

const POLL_MS = 400;

/** What a release does, in order. The job API may report its own step labels. */
export const RELEASE_STEPS = ["Part", "Make method", "Operations", "Inspection plan", "Activate", "Read-back"];

/** VITE_CARBON_ITEM_URL, e.g. "https://carbon.example.com/x/part/{id}"; no link when unset. */
const CARBON_ITEM_URL = (import.meta.env.VITE_CARBON_ITEM_URL as string | undefined) ?? "";

export function ReleaseDialog(props: { draft: Draft; onClose: () => void; onDone: () => void }) {
  const { draft } = props;
  const [job, setJob] = useState<JobState | null>(null);
  const [started, setStarted] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const onDone = useRef(props.onDone);
  onDone.current = props.onDone;

  const start = async () => {
    setStarted(true);
    setErr(null);
    try {
      const { job_id } = await (await api()).release(draft.id);
      setJob({ id: job_id, state: "queued", step: 0, total: 0, label: "Queued", steps: null, result: null, error: null });
    } catch (e) {
      setErr(String((e as Error).message ?? e));
      setStarted(false);
    }
  };

  // poll while running
  const jobId = job?.id;
  const running = job && (job.state === "queued" || job.state === "running");
  useEffect(() => {
    if (!jobId || !running) return;
    let stop = false;
    let t = 0;
    const tick = async () => {
      try {
        const j = await (await api()).getJob(jobId);
        if (stop) return;
        setJob(j);
        if (j.state === "done" || j.state === "failed") onDone.current();
        else t = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (!stop) { setErr(String((e as Error).message ?? e)); t = window.setTimeout(tick, POLL_MS * 4); }
      }
    };
    t = window.setTimeout(tick, POLL_MS / 2);
    return () => { stop = true; clearTimeout(t); };
  }, [jobId, running]);

  const r = job?.result;
  const done = job?.state === "done" && (!r || r.ok);
  const failed = job?.state === "failed";
  // step labels: from the job when it reports them, else the fixed release order
  const labels = job?.steps && job.steps.length === job.total ? job.steps : RELEASE_STEPS;
  const known = !!job?.steps && job.steps.length === job.total; // the job reports which step it is on
  const cur = known ? job!.step - 1 : -1;
  const link = done && r?.carbon_item_id && CARBON_ITEM_URL ? CARBON_ITEM_URL.replace("{id}", encodeURIComponent(r.carbon_item_id)) : null;

  return (
    <Dialog
      title={done ? "Released to Carbon" : failed ? "Release failed" : started ? "Releasing to Carbon" : "Release to Carbon"}
      onClose={props.onClose}
      footer={!started
        ? <><button className="btn" onClick={props.onClose}>Cancel</button><button className="btn primary" onClick={start}>Release</button></>
        : <>
          {link && <a className="btn" href={link} target="_blank" rel="noreferrer">Open in Carbon</a>}
          <button className="btn" onClick={props.onClose}>{done || failed ? "Close" : "Hide"}</button>
        </>}
    >
      {err && <div className="err-box">{err}</div>}
      {!started && (
        <p style={{ marginTop: 0 }}>
          Writes {draft.part.part_number} rev {draft.part.revision} to Carbon: part, make method,
          {" "}{draft.routing.operations.length} operations and an inspection plan with {draft.inspection.characteristics.length} characteristics,
          then reads it back and compares it with the approved draft.
        </p>
      )}
      {job && (
        <>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12 }} className="muted">
            <span>{done ? "Complete" : failed ? "Stopped" : known ? labels[cur] : job.state === "queued" ? "Queued" : "Writing to Carbon"}</span>
            {known && <span className="num">step {Math.min(job.step, job.total)} of {job.total}</span>}
          </div>
          <ul className="steps">
            {labels.map((label, i) => {
              const st = done ? "done"
                : failed ? (known && i < cur ? "done" : known && i === cur ? "fail" : "")
                  : known ? (i < cur ? "done" : i === cur ? "cur" : "") : "";
              return (
                <li key={label} className={st}>
                  <span className="mark">{st === "done" ? "✓" : st === "fail" ? "!" : ""}</span>
                  {label}
                  {i === 2 && <span className="faint num">{draft.routing.operations.length}</span>}
                  {i === 3 && <span className="faint num">{draft.inspection.characteristics.length}</span>}
                </li>
              );
            })}
          </ul>
          {!known && running && <div className="bar"><div style={{ width: job.state === "queued" ? "8%" : "55%" }} /></div>}
        </>
      )}
      {failed && <div className="err-box" style={{ marginTop: 10 }}>{job?.error ?? r?.error ?? "Release failed"}</div>}
      {done && <div className="released-head">✓ Released to Carbon</div>}
      {r && (
        <dl className="ids">
          <dt>Part</dt><dd>{r.carbon_item_id ?? "—"}</dd>
          <dt>Make method</dt><dd>{r.carbon_make_method_id ?? "—"}</dd>
          <dt>Operations</dt><dd>{r.carbon_operation_ids.length ? r.carbon_operation_ids.join(", ") : "—"}</dd>
          <dt>Inspection plan</dt><dd>{r.carbon_inspection_plan_id ?? "—"}</dd>
          <dt>API calls</dt><dd>{r.calls}</dd>
          <dt>Read-back</dt><dd style={{ fontFamily: "inherit" }}>{r.readback_diff.length === 0 ? "Matches the draft" : (
            <ul className="reasons" style={{ color: "var(--err)" }}>{r.readback_diff.map((x, i) => <li key={i}>{x}</li>)}</ul>
          )}</dd>
        </dl>
      )}
    </Dialog>
  );
}
