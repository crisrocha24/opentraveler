import { useEffect, useState } from "react";
import { api } from "../api";
import type { AuditRow, Draft } from "../types";
import { fmtTime } from "../format";

function show(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    // confidence objects: summarise instead of dumping JSON
    if ("ready" in o && "score" in o) return `${o.ready ? "ready" : "flagged"} ${Number(o.score).toFixed(2)}`;
    return JSON.stringify(v);
  }
  return String(v);
}

/** Audit trail from GET /drafts/{id}/audit, newest first. Falls back to draft.edits. */
export function HistoryTab(props: { draft: Draft }) {
  const { draft } = props;
  const [rows, setRows] = useState<AuditRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const stamp = `${draft.status}|${draft.edits.length}|${draft.approved_at ?? ""}`;

  useEffect(() => {
    let off = false;
    (async () => {
      try { const r = await (await api()).getAudit(draft.id); if (!off) { setRows(r); setErr(null); } }
      catch (e) {
        if (off) return;
        setErr(String((e as Error).message ?? e));
        setRows(draft.edits.map((e) => ({ ...e, at: String(e.at ?? ""), action: String(e.action ?? "edit") })));
      }
    })();
    return () => { off = true; };
  }, [draft.id, stamp]); // eslint-disable-line react-hooks/exhaustive-deps

  const list = rows ? [...rows].reverse() : [];
  return (
    <div className="tabbody">
      {err && <div className="warn-box" style={{ margin: 10 }}>Audit trail unavailable ({err}); showing draft edits.</div>}
      <table className="grid">
        <colgroup><col style={{ width: 128 }} /><col style={{ width: 96 }} /><col style={{ width: 108 }} /><col style={{ width: "34%" }} /><col /></colgroup>
        <thead>
          <tr><th>Time</th><th>By</th><th>Action</th><th>Field</th><th>Change</th></tr>
        </thead>
        <tbody>
          {list.map((e, i) => (
            <tr key={e.seq ?? i}>
              <td className="num">{fmtTime(e.at)}</td>
              <td>{show(e.actor ?? e.by)}</td>
              <td>{e.action}</td>
              <td className="num" style={{ wordBreak: "break-all" }}>{e.field ?? "—"}</td>
              <td>
                {e.old != null && <><span className="num diff-old">{show(e.old)}</span>{" → "}</>}
                {e.new != null && <span className={`num${e.old != null ? " diff-new" : ""}`}>{show(e.new)}</span>}
                {e.detail != null && <span className="muted"> {show(e.detail)}</span>}
              </td>
            </tr>
          ))}
          {rows && list.length === 0 && <tr><td colSpan={5} className="empty">No history yet.</td></tr>}
          {!rows && <tr><td colSpan={5} className="empty">Loading…</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
