import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  flexRender, getCoreRowModel, getFilteredRowModel, getSortedRowModel, useReactTable,
  type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { api, type UploadFields } from "../api";
import type { DraftSummary } from "../types";
import { StatusChip } from "../components/Chips";
import { Dialog } from "../components/Dialog";
import { fmtAgo, fmtTime } from "../format";

const STEP_RE = /\.(step|stp)$/i;

function UploadDialog(props: { onClose: () => void; onUploaded: (id: string | null) => void; initialFile?: File | null }) {
  const [file, setFile] = useState<File | null>(null);
  const [f, setF] = useState({ part_number: "", revision: "A", description: "", material: "", quantity: "" });
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const take = (fl: File | undefined) => {
    if (!fl) return;
    if (!STEP_RE.test(fl.name)) { setErr(`${fl.name} is not a STEP file (.step, .stp).`); return; }
    setErr(null);
    setFile(fl);
    if (!f.part_number) {
      const base = fl.name.replace(STEP_RE, "");
      const m = /^(.*?)[_ -]+(?:rev)?([A-Z]{1,2})$/i.exec(base);
      setF((s) => ({ ...s, part_number: m ? m[1] : base, revision: m ? m[2].toUpperCase() : s.revision }));
    }
  };

  // a file dropped on the page opens this dialog with it
  const initial = useRef(props.initialFile);
  useEffect(() => { if (initial.current) take(initial.current); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const valid = !!file && f.part_number.trim() !== "" && (f.quantity === "" || /^\d+$/.test(f.quantity));
  const submit = async () => {
    if (!valid || !file) return;
    setBusy(true);
    setErr(null);
    try {
      const fields: UploadFields = { file, ...f, part_number: f.part_number.trim(), revision: f.revision.trim() || "A" };
      const r = await (await api()).uploadPart(fields);
      props.onUploaded(r.id);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    } finally { setBusy(false); }
  };

  const field = (k: keyof typeof f, label: string, extra?: React.InputHTMLAttributes<HTMLInputElement>, full = false) => (
    <label className={full ? "full" : undefined}>
      {label}
      <input value={f[k]} onChange={(e) => setF((s) => ({ ...s, [k]: e.target.value }))} disabled={busy}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void submit(); } }} {...extra} />
    </label>
  );

  return (
    <Dialog title="New part" onClose={props.onClose}
      footer={<>
        <button className="btn" onClick={props.onClose}>Cancel</button>
        <button className="btn primary" disabled={!valid || busy} onClick={submit}>{busy ? "Uploading…" : "Upload and draft"}</button>
      </>}>
      {err && <div className="err-box">{err}</div>}
      <div className="form">
        <div
          className={`drop${over ? " over" : ""}${file ? " has" : ""}`}
          onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]); }}
        >
          {file ? <><b>{file.name}</b> <span className="muted">{(file.size / 1024).toFixed(0)} KB · click to replace</span></>
            : <>Drop a STEP file here, or click to choose</>}
          <input ref={input} type="file" accept=".step,.stp" hidden onChange={(e) => take(e.target.files?.[0])} />
        </div>
        {field("part_number", "Part number *", { autoFocus: true })}
        {field("revision", "Revision")}
        {field("description", "Description", undefined, true)}
        {field("material", "Material", { placeholder: "e.g. 6061-T6 (leave blank to be asked)" })}
        {field("quantity", "Typical lot size", { inputMode: "numeric", placeholder: "pcs" })}
      </div>
    </Dialog>
  );
}

export function PartsList(props: { toast: (m: string, err?: boolean) => void }) {
  const [rows, setRows] = useState<DraftSummary[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [upload, setUpload] = useState<{ file: File | null } | null>(null);
  const [sorting, setSorting] = useState<SortingState>([{ id: "updated_at", desc: true }]);
  const [filter, setFilter] = useState("");
  const [pageDrag, setPageDrag] = useState(false);

  const load = useCallback(async () => {
    try { setRows(await (await api()).listDrafts()); setErr(null); }
    catch (e) { setErr(String((e as Error).message ?? e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const columns = useMemo<ColumnDef<DraftSummary>[]>(() => [
    { accessorKey: "part_number", header: "Part number", cell: (c) => <a href={`#/drafts/${encodeURIComponent(c.row.original.id)}`}><b>{c.getValue<string>()}</b></a> },
    { accessorKey: "revision", header: "Rev", cell: (c) => <span className="num">{c.getValue<string>()}</span> },
    { accessorKey: "description", header: "Description", cell: (c) => <span className="muted">{c.getValue<string>()}</span> },
    {
      accessorKey: "status", header: "Status", cell: (c) => {
        const pend = c.row.original.pending;
        if (!pend) return <StatusChip s={c.row.original.status} />;
        return pend.state === "failed"
          ? <span className="chip err" title={pend.error ?? ""}>Drafting failed</span>
          : <span className="chip neutral">Drafting…</span>;
      },
    },
    {
      accessorKey: "flags", header: "Flags", cell: (c) => {
        const r = c.row.original;
        if (r.status === "released" || r.status === "approved" || r.flags == null || r.pending) return <span className="faint">—</span>;
        return (
          <span style={{ display: "inline-flex", gap: 4 }}>
            {r.flags > 0 ? <span className="chip warn" style={{ cursor: "inherit" }}>{r.flags} flagged</span> : <span className="chip ok">0</span>}
            {!!r.questions && <span className="chip neutral">{r.questions} question{r.questions > 1 ? "s" : ""}</span>}
          </span>
        );
      },
    },
    {
      accessorKey: "updated_at", header: "Updated", sortingFn: "alphanumeric",
      cell: (c) => <span title={fmtTime(c.getValue<string | null>())}><span className="num">{fmtTime(c.getValue<string | null>())}</span> <span className="faint">{fmtAgo(c.getValue<string | null>())}</span></span>,
    },
  ], []);

  const table = useReactTable({
    data: rows ?? [], columns, state: { sorting, globalFilter: filter },
    onSortingChange: setSorting, onGlobalFilterChange: setFilter,
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel(), getFilteredRowModel: getFilteredRowModel(),
  });

  const onUploaded = (id: string | null) => {
    setUpload(null);
    props.toast("Uploaded. Drafting started.");
    if (id) location.hash = `#/drafts/${encodeURIComponent(id)}`;
    else void load();
  };

  return (
    <div className="page"
      onDragOver={(e) => { if (!upload && e.dataTransfer.types.includes("Files")) { e.preventDefault(); setPageDrag(true); } }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setPageDrag(false); }}
      onDrop={(e) => { e.preventDefault(); setPageDrag(false); const fl = e.dataTransfer.files[0]; if (fl) setUpload({ file: fl }); }}
    >
      <div className="page-head">
        <h1>Parts</h1>
        <span className="muted">{rows ? `${rows.length} drafts` : ""}</span>
        <div className="spacer" />
        <input className="search" placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Escape") setFilter(""); }} />
        <button className="btn" onClick={() => void load()}>Refresh</button>
        <button className="btn primary" onClick={() => setUpload({ file: null })}>Upload STEP…</button>
      </div>
      {err && <div className="err-box">Could not load drafts: {err}</div>}
      <div className="card" style={pageDrag ? { outline: "2px dashed var(--accent)", outlineOffset: 2 } : undefined}>
        <table className="grid">
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => (
                  <th key={h.id} className="sortable" onClick={h.column.getToggleSortingHandler()}>
                    {flexRender(h.column.columnDef.header, h.getContext())}
                    {({ asc: " ▴", desc: " ▾" } as Record<string, string>)[h.column.getIsSorted() as string] ?? ""}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr key={r.id} className="clickable" onClick={(e) => {
                if ((e.target as HTMLElement).closest("a")) return;
                location.hash = `#/drafts/${encodeURIComponent(r.original.id)}`;
              }}>
                {r.getVisibleCells().map((c) => <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
              </tr>
            ))}
            {rows && rows.length === 0 && (
              <tr><td colSpan={columns.length} className="empty">No drafts. Upload a STEP file to create one.</td></tr>
            )}
            {!rows && !err && <tr><td colSpan={columns.length} className="empty">Loading…</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="faint" style={{ fontSize: 12 }}>Drop a STEP file anywhere on this page to upload it.</p>
      {upload && <UploadDialog initialFile={upload.file} onClose={() => setUpload(null)} onUploaded={onUploaded} />}
    </div>
  );
}
