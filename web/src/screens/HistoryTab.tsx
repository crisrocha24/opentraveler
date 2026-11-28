import type { Draft } from "../types";
import { fmtTime } from "../format";

const show = (v: unknown) => (v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

const KNOWN = new Set(["at", "timestamp", "time", "by", "user", "action", "kind", "target", "field", "old", "new", "detail"]);

export function HistoryTab(props: { draft: Draft }) {
  const rows = [...props.draft.edits].reverse();
  return (
    <div className="tabbody">
      <table className="grid">
        <colgroup><col style={{ width: 128 }} /><col style={{ width: 90 }} /><col style={{ width: 76 }} /><col style={{ width: 80 }} /><col /></colgroup>
        <thead>
          <tr><th>Time</th><th>By</th><th>Action</th><th>Target</th><th>Change</th></tr>
        </thead>
        <tbody>
          {rows.map((e, i) => {
            const extra = Object.entries(e).filter(([k]) => !KNOWN.has(k));
            return (
              <tr key={i}>
                <td className="num">{fmtTime((e.at ?? e.timestamp ?? e.time) as string | undefined)}</td>
                <td>{show(e.by ?? e.user)}</td>
                <td>{show(e.action ?? e.kind)}</td>
                <td className="num">{show(e.target)}</td>
                <td>
                  {e.field != null && <span className="num" style={{ marginRight: 6 }}>{show(e.field)}</span>}
                  {"old" in e && <span className="num diff-old">{show(e.old)}</span>}
                  {"old" in e && " → "}
                  {"new" in e && <span className="num diff-new">{show(e.new)}</span>}
                  {e.detail != null && <span className="muted">{show(e.detail)}</span>}
                  {extra.length > 0 && <span className="faint num"> {extra.map(([k, v]) => `${k}=${show(v)}`).join(" ")}</span>}
                </td>
              </tr>
            );
          })}
          {rows.length === 0 && <tr><td colSpan={5} className="empty">No edits yet.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
