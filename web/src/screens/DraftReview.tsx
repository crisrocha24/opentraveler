import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DraftPending, api, fileName } from "../api";
import type { CharacteristicPatch, Draft, OperationPatch, Vec3 } from "../types";
import { countFlags, facesFor, flaggedLines, lineKey, type LineRef } from "../flags";
import { Viewer } from "../components/Viewer";
import { StatusChip } from "../components/Chips";
import { dialogOpen } from "../components/Dialog";
import { RoutingTab } from "./RoutingTab";
import { InspectionTab } from "./InspectionTab";
import { DrawingTab } from "./DrawingTab";
import { QuestionsTab } from "./QuestionsTab";
import { HistoryTab } from "./HistoryTab";
import { ApproveDialog, ReleaseDialog, ShortcutsDialog } from "./ReviewDialogs";
import { fmtTime } from "../format";

type Tab = "routing" | "inspection" | "drawing" | "questions" | "history";
const TABS: { id: Tab; label: string }[] = [
  { id: "routing", label: "Routing" },
  { id: "inspection", label: "Inspection" },
  { id: "drawing", label: "Drawing" },
  { id: "questions", label: "Questions" },
  { id: "history", label: "History" },
];

function axisName(a: Vec3): string {
  const comps: [string, number][] = [["X", a.x], ["Y", a.y], ["Z", a.z]];
  const [n, v] = comps.reduce((best, c) => (Math.abs(c[1]) > Math.abs(best[1]) ? c : best));
  return `${v < 0 ? "−" : "+"}${n}`;
}

/** Flag count that counts down (or up) to its new value and pulses on change. */
function FlagCounter(props: { n: number; accepted?: boolean }) {
  const [shown, setShown] = useState(props.n);
  const [pulse, setPulse] = useState(false);
  const from = useRef(props.n);
  useEffect(() => {
    if (props.n === from.current) return;
    const a = from.current, b = props.n, t0 = performance.now(), ms = 320;
    from.current = b;
    setPulse(false);
    requestAnimationFrame(() => setPulse(true));
    let raf = 0;
    const tick = (t: number) => {
      const k = Math.min(1, (t - t0) / ms);
      setShown(Math.round(a + (b - a) * k));
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [props.n]);
  if (props.accepted && props.n) {
    return <span className="flagcount none" title="Flagged lines accepted as drafted at approval"><span className="n">{props.n}</span> accepted</span>;
  }
  return (
    <span className={`flagcount ${props.n ? "has" : "none"}${pulse ? " pulse" : ""}`} title="Flagged lines (routing + inspection + drawing)"
      onAnimationEnd={() => setPulse(false)}>
      {props.n || shown ? <><span className="n">{shown}</span> flagged</> : "No flags"}
    </span>
  );
}

function parseKey(k: string | null): LineRef | null {
  if (!k) return null;
  if (k.startsWith("op:")) return { kind: "op", seq: Number(k.slice(3)) };
  if (k.startsWith("char:")) return { kind: "char", id: k.slice(5) };
  return null;
}

export function DraftReview(props: { id: string; reviewer: string; toast: (msg: string, err?: boolean) => void }) {
  const { id, toast } = props;
  const [draft, setDraft] = useState<Draft | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("routing");
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<null | "approve" | "release" | "keys">(null);

  const [pending, setPending] = useState<{ state: string; error: string | null } | null>(null);
  const load = useCallback(async () => {
    try { setDraft(await (await api()).getDraft(id)); setLoadErr(null); setPending(null); }
    catch (e) {
      if (e instanceof DraftPending) setPending({ state: e.state, error: e.error });
      else setLoadErr(String((e as Error).message ?? e));
    }
  }, [id]);
  useEffect(() => { void load(); }, [load]);
  // an upload is drafted in the background; poll until the draft exists
  useEffect(() => {
    if (!pending || pending.state === "failed") return;
    const t = setTimeout(() => void load(), 1500);
    return () => clearTimeout(t);
  }, [pending, load]);

  const run = useCallback(async (fn: () => Promise<Draft>) => {
    try { setDraft(await fn()); return true; }
    catch (e) { toast(String((e as Error).message ?? e), true); return false; }
  }, [toast]);

  const flags = useMemo(() => (draft ? countFlags(draft) : null), [draft]);
  const flagged = useMemo(() => (draft ? flaggedLines(draft) : []), [draft]);
  const sel = parseKey(selected);
  const faces = useMemo(() => (draft ? facesFor(draft, sel) : []), [draft, selected]); // eslint-disable-line react-hooks/exhaustive-deps
  const [hovered, setHovered] = useState<string | null>(null);
  const hoverFaces = useMemo(() => (draft ? facesFor(draft, parseKey(hovered)) : []), [draft, hovered]);
  const [setupMode, setSetupMode] = useState(false);
  const [setupIdx, setSetupIdx] = useState(0);
  /** Machining setups: operations whose features carry an approach axis. */
  const setups = useMemo(() => {
    if (!draft) return [];
    const byId = new Map(draft.geometry.features.map((f) => [f.id, f]));
    return draft.routing.operations.flatMap((op) => {
      const axis = op.feature_ids.map((f) => byId.get(f)?.axis).find((a) => a);
      return axis ? [{ op, axis }] : [];
    });
  }, [draft]);
  const stepSetup = useCallback((d: -1 | 0 | 1) => {
    if (!setups.length) return;
    setSetupIdx((i) => {
      const n = d === 0 ? Math.min(i, setups.length - 1) : (i + d + setups.length) % setups.length;
      const key = `op:${setups[n].op.seq}`;
      setSelected(key);
      setTab("routing");
      return n;
    });
  }, [setups]);

  // The API lets an approved draft be edited (the approval is revoked); a draft
  // being released, or already released, is frozen here.
  const locked = !draft || ["releasing", "released"].includes(draft.status);

  const select = useCallback((key: string | null) => {
    setSelected(key);
    setEditing((e) => (e && e !== key ? null : e));
    const l = parseKey(key);
    if (l && draft) {
      const isFlagged = l.kind === "op"
        ? !draft.routing.operations.find((o) => o.seq === l.seq)?.confidence.ready
        : !draft.inspection.characteristics.find((c) => c.id === l.id)?.confidence.ready;
      if (isFlagged) setExpanded((s) => (s.has(key!) ? s : new Set(s).add(key!)));
    }
  }, [draft]);

  const goto = useCallback((l: LineRef) => {
    setTab((t) => (l.kind === "op" ? "routing" : t === "drawing" ? "drawing" : "inspection"));
    select(lineKey(l));
  }, [select]);

  const toggleExpand = useCallback((key: string) => {
    setExpanded((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n; });
  }, []);

  const patchOp = useCallback(async (seq: number, patch: OperationPatch) => {
    await run(async () => (await api()).patchOperation(id, seq, patch));
  }, [id, run]);
  const patchChar = useCallback(async (cid: string, patch: CharacteristicPatch) => {
    await run(async () => (await api()).patchCharacteristic(id, cid, patch));
  }, [id, run]);

  const accept = useCallback(async (key: string) => {
    const l = parseKey(key);
    if (!l || !draft || locked) return;
    const idx = flagged.findIndex((f) => lineKey(f) === key);
    if (idx < 0) return;
    const next = flagged[idx + 1] ?? flagged[idx - 1] ?? null;
    const ok = await run(async () => l.kind === "op"
      ? (await api()).patchOperation(id, l.seq, { accept: true })
      : (await api()).patchCharacteristic(id, l.id, { accept: true }));
    if (ok) {
      setExpanded((s) => { const n = new Set(s); n.delete(key); return n; });
      if (next) goto(next);
    }
  }, [draft, flagged, goto, id, locked, run]);

  // keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t && (t.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName))) return;
      if (dialogOpen() || !draft) return;
      const all: LineRef[] = tab === "inspection" || tab === "drawing"
        ? draft.inspection.characteristics.map((c): LineRef => ({ kind: "char", id: c.id }))
        : draft.routing.operations.map((o): LineRef => ({ kind: "op", seq: o.seq }));
      const step = (list: LineRef[], dir: 1 | -1) => {
        if (!list.length) return;
        const order = [...draft.routing.operations.map((o) => `op:${o.seq}`), ...draft.inspection.characteristics.map((c) => `char:${c.id}`)];
        const pos = selected ? order.indexOf(selected) : -1;
        const keys = list.map(lineKey);
        let target: string | undefined;
        if (dir === 1) target = keys.find((k) => order.indexOf(k) > pos) ?? keys[0];
        else target = [...keys].reverse().find((k) => pos < 0 || order.indexOf(k) < pos) ?? keys[keys.length - 1];
        goto(parseKey(target)!);
      };
      switch (e.key) {
        case "j": step(flagged.length ? flagged : all, 1); break;
        case "k": step(flagged.length ? flagged : all, -1); break;
        case "ArrowDown": step(all, 1); break;
        case "ArrowUp": step(all, -1); break;
        case "Enter":
          if (selected && !locked) {
            const l = parseKey(selected)!;
            setTab(l.kind === "op" ? "routing" : "inspection");
            setEditing(selected);
          } else return;
          break;
        case "a": if (selected) void accept(selected); else return; break;
        case "s": if (setups.length) { setSetupMode((m) => !m); stepSetup(0); } else return; break;
        case "ArrowLeft": if (setupMode) stepSetup(-1); else return; break;
        case "ArrowRight": if (setupMode) stepSetup(1); else return; break;
        case "Escape": if (setupMode) setSetupMode(false); else if (selected) setSelected(null); else return; break;
        case "?": setDialog("keys"); break;
        case "1": case "2": case "3": case "4": case "5": setTab(TABS[Number(e.key) - 1].id); break;
        default: return;
      }
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [draft, flagged, selected, tab, locked, goto, accept, setups, setupMode, stepSetup]);

  if (loadErr) return <div className="page"><div className="err-box">Could not load draft {id}: {loadErr}</div><a href="#/">Back to parts</a></div>;
  if (pending) {
    return (
      <div className="page">
        {pending.state === "failed"
          ? <div className="err-box">Drafting failed: {pending.error ?? "no detail"}</div>
          : <p className="muted">Drafting {id}: {pending.state}. Geometry, routing, inspection plan and drawing are being generated; this page opens the draft when it is ready.</p>}
        <a href="#/">Back to parts</a>
      </div>
    );
  }
  if (!draft || !flags) return <div className="page muted">Loading draft…</div>;

  const p = draft.part;
  const blockers = flags.total + flags.questions;
  const approveTip = blockers
    ? [flags.ops + flags.chars ? `${flags.ops + flags.chars} flagged line${flags.ops + flags.chars > 1 ? "s" : ""}` : "",
      flags.drawing ? "drawing flagged" : "",
      flags.questions ? `${flags.questions} open question${flags.questions > 1 ? "s" : ""}` : ""].filter(Boolean).join(", ")
    : "";

  const selLabel = (() => {
    if (!sel) return null;
    const fmap = new Map(draft.geometry.features.map((f) => [f.id, f]));
    if (sel.kind === "op") {
      const o = draft.routing.operations.find((x) => x.seq === sel.seq);
      if (!o) return null;
      const fs = o.feature_ids.map((f) => `${f} ${fmap.get(f)?.kind ?? ""}`).join(", ");
      return `Op ${o.seq} · ${fs || "no features"}${faces.length ? ` · ${faces.length} faces` : ""}`;
    }
    const c = draft.inspection.characteristics.find((x) => x.id === sel.id);
    if (!c) return null;
    const f = c.feature_id ? fmap.get(c.feature_id) : null;
    return `${c.id} ${c.description} · ${f ? `${f.id} ${f.kind}` : "no feature"}${faces.length ? ` · ${faces.length} faces` : ""}`;
  })();

  /** The line a face belongs to, preferring the table that is showing. */
  const lineForFace = (face: number): LineRef | null => {
    const feat = draft.geometry.features.find((f) => f.face_ids.includes(face));
    if (!feat) return null;
    if (tab === "inspection" || tab === "drawing") {
      const c = draft.inspection.characteristics.find((x) => x.feature_id === feat.id);
      if (c) return { kind: "char", id: c.id };
    }
    const o = draft.routing.operations.find((x) => x.feature_ids.includes(feat.id));
    return o ? { kind: "op", seq: o.seq } : null;
  };
  const onPickFace = (face: number) => { const l = lineForFace(face); if (l) goto(l); };
  const onHoverFace = (face: number | null) => { const l = face == null ? null : lineForFace(face); setHovered(l ? lineKey(l) : null); };

  const setup = setupMode && setups[setupIdx] ? setups[setupIdx] : null;
  const setupView = setup ? {
    axis: setup.axis,
    label: `Op ${setup.op.seq} · ${setup.op.work_center_id} · setup ${setupIdx + 1} of ${setups.length} · tool along ${axisName(setup.axis)}`,
  } : null;

  const tabCount = (t: Tab): { n: number; warn: boolean } | null => {
    if (t === "routing") return { n: flags.ops || draft.routing.operations.length, warn: flags.ops > 0 };
    if (t === "inspection") return { n: flags.chars || draft.inspection.characteristics.length, warn: flags.chars > 0 };
    if (t === "questions") return flags.questions ? { n: flags.questions, warn: true } : null;
    if (t === "drawing") return flags.drawing ? { n: 1, warn: true } : null;
    if (t === "history") return { n: draft.edits.length, warn: false };
    return null;
  };

  const tabProps = {
    draft, selectedKey: selected, onSelect: select, editingKey: editing, onEditingChange: setEditing,
    expanded, onToggleExpand: toggleExpand, onAccept: (k: string) => void accept(k), locked,
    hoveredKey: hovered, onHover: setHovered,
  };

  // drawing: balloons linked to the hovered line (a characteristic, or an op's checks)
  const hov = parseKey(hovered);
  const hoverChars = !hov ? [] : hov.kind === "char" ? [hov.id]
    : draft.routing.operations.find((o) => o.seq === hov.seq)?.inspection_characteristic_ids ?? [];

  return (
    <div className="review">
      <div className="topbar">
        <a href="#/" className="btn icon ghost" title="Back to parts" aria-label="Back to parts">
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M9 2L4 7l5 5" stroke="currentColor" strokeWidth="1.6" fill="none" strokeLinecap="round" /></svg>
        </a>
        <div className="title">
          <span className="pn">{p.part_number} <span className="muted" style={{ fontWeight: 400 }}>rev {p.revision}</span></span>
          <span className="sub">{p.description}{p.material ? ` · ${p.material}` : ""}{p.quantity ? ` · lot ${p.quantity}` : ""}</span>
        </div>
        <StatusChip s={draft.status} />
        {draft.approved_by && <span className="muted" style={{ fontSize: 12 }}>by {draft.approved_by} {fmtTime(draft.approved_at)}</span>}
        <div className="spacer" />
        <FlagCounter n={flags.total} accepted={!!draft.approved_by} />
        {flags.questions > 0 && <span className="flagcount has" title="Open questions">{flags.questions} question{flags.questions > 1 ? "s" : ""}</span>}
        <button className="btn ghost" title="Keyboard shortcuts (?)" onClick={() => setDialog("keys")}><kbd>?</kbd></button>
        {(draft.status === "drafted" || draft.status === "in_review") && (
          <>
            {flags.total > 0 && (
              <button className="btn warn" onClick={() => setDialog("approve")}>Accept flagged…</button>
            )}
            <span className="tip" data-tip={blockers ? `Resolve first: ${approveTip}` : undefined}>
              <button className="btn primary" disabled={blockers > 0} onClick={() => setDialog("approve")}>Approve</button>
            </span>
          </>
        )}
        {(draft.status === "approved" || draft.status === "releasing" || (draft.status === "failed" && !!draft.approved_by)) && (
          <button className="btn primary" onClick={() => setDialog("release")}>Release…</button>
        )}
      </div>

      <div className="split">
        <div className="left">
          <Viewer
            draftId={draft.id}
            glbName={draft.geometry.glb_path ? fileName(draft.geometry.glb_path) : null}
            highlight={hovered ? hoverFaces : faces}
            frame={faces}
            label={selLabel}
            setup={setupView}
            onPickFace={onPickFace}
            onHoverFace={onHoverFace}
          />
          {setups.length > 0 && (
            <div className="setup-bar">
              {setupMode ? (
                <>
                  <button className="btn small icon" title="Previous setup (←)" onClick={() => stepSetup(-1)}>‹</button>
                  <span className="num">Setup {setupIdx + 1}/{setups.length}</span>
                  <button className="btn small icon" title="Next setup (→)" onClick={() => stepSetup(1)}>›</button>
                  <button className="btn small" onClick={() => setSetupMode(false)} title="Back to the free view (Esc)">Done</button>
                </>
              ) : (
                <button className="btn small" onClick={() => { setSetupMode(true); stepSetup(0); }} title="Show each setup as the part sits on the machine (s)">
                  Setups <span className="faint">{setups.length}</span>
                </button>
              )}
            </div>
          )}
        </div>
        <div className="right">
          <div className="tabs" role="tablist">
            {TABS.map((t, i) => {
              const c = tabCount(t.id);
              return (
                <button key={t.id} role="tab" aria-selected={tab === t.id} className={`tab${tab === t.id ? " active" : ""}`}
                  title={`${t.label} (${i + 1})`} onClick={() => setTab(t.id)}>
                  {t.label}{c && <span className={`count${c.warn ? " warn" : ""}`}>{c.n}</span>}
                </button>
              );
            })}
          </div>
          {tab === "routing" && <RoutingTab {...tabProps} onPatch={patchOp} />}
          {tab === "inspection" && <InspectionTab {...tabProps} onPatch={patchChar} />}
          {tab === "drawing" && (
            <DrawingTab draft={draft} selectedCharId={sel?.kind === "char" ? sel.id : null}
              hoverCharIds={hoverChars}
              onHoverChar={(cid) => setHovered(cid ? `char:${cid}` : null)}
              onSelectChar={(cid) => select(`char:${cid}`)} />
          )}
          {tab === "questions" && (
            <QuestionsTab draft={draft} locked={locked}
              onAnswer={async (field, value) => run(async () => (await api()).answer(id, { [field]: value }))} />
          )}
          {tab === "history" && <HistoryTab draft={draft} />}
        </div>
      </div>

      {dialog === "keys" && <ShortcutsDialog onClose={() => setDialog(null)} />}
      {dialog === "approve" && (
        <ApproveDialog
          draft={draft}
          flagged={flagged}
          reviewer={props.reviewer}
          onClose={() => setDialog(null)}
          onApprove={async (accept) => {
            const ok = await run(async () => (await api()).approve(id, accept));
            if (ok) { setDialog(null); setSelected(null); toast("Draft approved"); }
          }}
        />
      )}
      {dialog === "release" && (
        <ReleaseDialog draft={draft} onClose={() => { setDialog(null); void load(); }} onDone={() => void load()} />
      )}
    </div>
  );
}
