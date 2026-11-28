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
    ["c", "Colour faces: material, setups, features"],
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

  const ops = draft.routing.operations, chars = draft.inspection.characteristics;
  const setupMin = ops.reduce((a, o) => a + o.setup_min, 0);
  // what each step writes, from the approved draft
  const detail = (label: string): string => ({
    "Part": `${draft.part.part_number} rev ${draft.part.revision}${draft.part.material ? ` · ${draft.part.material}` : ""}`,
    "Make method": `${ops.length} operations · ${setupMin.toFixed(0)} min setup`,
    "Operations": `${ops.length} operations, ${new Set(ops.map((o) => o.work_center_id)).size} work centers`,
    "Inspection plan": `${chars.length} characteristics, ${chars.filter((c) => c.critical).length} critical`,
    "Activate": "Part and make method set active",
    "Read-back": "Carbon compared with the approved draft",
  } as Record<string, string>)[label] ?? "";
  const pct = done ? 100 : known ? ((Math.max(0, cur) + 0.5) / job!.total) * 100 : job ? 10 : 0;

  return (
    <Dialog
      title={done ? "Released to Carbon" : failed ? "Release failed" : started ? "Releasing to Carbon" : "Release to Carbon"}
      onClose={props.onClose}
      wide
      footer={!started
        ? <><button className="btn" onClick={props.onClose}>Cancel</button><button className="btn primary" onClick={start}>Release to Carbon</button></>
        : <>
          {link && <a className="btn" href={link} target="_blank" rel="noreferrer">Open in Carbon</a>}
          <button className={`btn${done ? " primary" : ""}`} onClick={props.onClose}>{done || failed ? "Close" : "Hide"}</button>
        </>}
    >
      {err && <div className="err-box">{err}</div>}
      {!started && (
        <>
          <p style={{ marginTop: 0 }} className="muted">
            Writes the approved draft to Carbon in six steps, then reads it back and compares it with the draft.
            Approved by {draft.approved_by ?? "—"}.
          </p>
          <div className="rel-tiles">
            <div><span className="k">Part</span><b className="num">{draft.part.part_number}</b><span className="faint">rev {draft.part.revision}</span></div>
            <div><span className="k">Operations</span><b className="num">{ops.length}</b><span className="faint">{setupMin.toFixed(0)} min setup</span></div>
            <div><span className="k">Characteristics</span><b className="num">{chars.length}</b><span className="faint">{chars.filter((c) => c.critical).length} critical</span></div>
            <div><span className="k">Drawing</span><b className="num">{draft.drawing.sheet}</b><span className="faint">{draft.drawing.dimensions.filter((x) => x.balloon != null).length} balloons</span></div>
          </div>
        </>
      )}
      {job && (
        <div className={`release${done ? " done" : ""}${failed ? " failed" : ""}`}>
          <div className="rel-head">
            <span>{done ? "Complete" : failed ? "Stopped" : known ? `Writing: ${labels[cur]}` : job.state === "queued" ? "Queued" : "Writing to Carbon"}</span>
            {known && <span className="num faint">step {Math.min(job.step, job.total)} of {job.total}</span>}
          </div>
          <div className="bar"><div style={{ width: `${pct}%` }} /></div>
          <ol className="steps">
            {labels.map((label, i) => {
              const st = done ? "done"
                : failed ? (known && i < cur ? "done" : known && i === cur ? "fail" : "")
                  : known ? (i < cur ? "done" : i === cur ? "cur" : "") : "";
              return (
                <li key={label} className={st} style={{ ["--i" as string]: i }}>
                  <span className="mark">
                    {st === "done" ? <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 5.3l2 2L8 3" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
                      : st === "fail" ? "!" : st === "cur" ? null : <span className="num">{i + 1}</span>}
                  </span>
                  <span className="st-body">
                    <span className="st-l">{label}</span>
                    <span className="st-d">{detail(label)}</span>
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      )}
      {failed && <div className="err-box" style={{ marginTop: 10 }}>{job?.error ?? r?.error ?? "Release failed"}</div>}
      {done && (
        <div className="released-head">
          <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="10" className="c" /><path d="M6.5 11.3l3 3 6-6.3" className="t" /></svg>
          Released to Carbon
          {r && <span className="faint num" style={{ fontWeight: 400, marginLeft: "auto" }}>{r.calls} API calls</span>}
        </div>
      )}
      {r && (
        <dl className="ids">
          <IdRow k="Part" v={r.carbon_item_id} i={0} />
          <IdRow k="Make method" v={r.carbon_make_method_id} i={1} />
          <IdRow k="Operations" v={r.carbon_operation_ids.length ? r.carbon_operation_ids.join(", ") : null} i={2} />
          <IdRow k="Inspection plan" v={r.carbon_inspection_plan_id} i={3} />
          <div className="idrow" style={{ ["--i" as string]: 4 }}>
            <dt>Read-back</dt>
            <dd className={r.readback_diff.length ? "bad" : "good"}>{r.readback_diff.length === 0 ? "Matches the approved draft, 0 differences" : (
              <ul className="reasons" style={{ color: "var(--err)" }}>{r.readback_diff.map((x, i) => <li key={i}>{x}</li>)}</ul>
            )}</dd>
          </div>
        </dl>
      )}
    </Dialog>
  );
}

function IdRow(props: { k: string; v: string | null | undefined; i: number }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="idrow" style={{ ["--i" as string]: props.i }}>
      <dt>{props.k}</dt>
      <dd className="num">{props.v ?? "—"}</dd>
      {props.v && (
        <button className="btn small ghost copy" title="Copy" onClick={() => {
          void navigator.clipboard?.writeText(props.v!).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1200); }, () => undefined);
        }}>{copied ? "Copied" : "Copy"}</button>
      )}
    </div>
  );
}
