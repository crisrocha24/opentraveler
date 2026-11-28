import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { MOCK, api, fileName } from "../api";
import type { Draft } from "../types";
import { ConfidenceChip } from "../components/Chips";
import { fmtTol } from "../format";

/** Parse the drawing SVG, strip anything executable, and tag balloons. */
function prepareSvg(text: string): { svg: SVGSVGElement; aspect: number } | null {
  const doc = new DOMParser().parseFromString(text, "image/svg+xml");
  const svg = doc.documentElement as unknown as SVGSVGElement;
  if (!svg || svg.nodeName.toLowerCase() !== "svg") return null;
  doc.querySelectorAll("script, foreignObject").forEach((n) => n.remove());
  doc.querySelectorAll("*").forEach((el) => {
    for (const a of [...el.attributes]) {
      if (/^on/i.test(a.name) || (/href$/i.test(a.name) && /^\s*javascript:/i.test(a.value))) el.removeAttribute(a.name);
    }
  });
  // Balloons without data attributes: a <text> holding an integer next to a <circle>.
  doc.querySelectorAll("text").forEach((t) => {
    const p = t.parentElement;
    if (!p || p.closest("[data-balloon]")) return;
    const n = (t.textContent ?? "").trim();
    if (/^\d{1,3}$/.test(n) && p.querySelector(":scope > circle")) {
      p.setAttribute("data-balloon", n);
      p.classList.add("balloon");
    }
  });
  const vb = svg.getAttribute("viewBox")?.split(/[\s,]+/).map(Number);
  const aspect = vb && vb.length === 4 && vb[2] > 0 && vb[3] > 0 ? vb[2] / vb[3] : 420 / 297;
  svg.removeAttribute("width");
  svg.removeAttribute("height");
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  return { svg, aspect };
}

const SHEET_W = 1200; // css px at zoom 1

export function DrawingTab(props: {
  draft: Draft;
  selectedCharId: string | null;
  hoverCharIds?: string[];
  onHoverChar?: (id: string | null) => void;
  onSelectChar: (id: string) => void;
}) {
  const { draft } = props;
  const name = fileName(draft.drawing.svg_path);
  const wrap = useRef<HTMLDivElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const [aspect, setAspect] = useState(420 / 297);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [err, setErr] = useState("");
  const [view, setView] = useState({ s: 0.5, x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const fitted = useRef(false);

  const balloonToChar = useMemo(() => {
    const m = new Map<string, string>();
    for (const d of draft.drawing.dimensions) if (d.balloon != null && d.characteristic_id) m.set(String(d.balloon), d.characteristic_id);
    return m;
  }, [draft.drawing.dimensions]);
  const charToBalloon = useMemo(() => new Map([...balloonToChar].map(([b, c]) => [c, b])), [balloonToChar]);
  const charOf = (g: Element) => g.getAttribute("data-characteristic-id") ?? balloonToChar.get(g.getAttribute("data-balloon") ?? "") ?? null;
  const hovKey = (props.hoverCharIds ?? []).join(",");

  useEffect(() => {
    let cancelled = false;
    setState("loading");
    fitted.current = false;
    (async () => {
      try {
        const text = await (await api()).getFile(draft.id, name, "text");
        const p = prepareSvg(text);
        if (cancelled) return;
        if (!p) throw new Error("not an SVG");
        sheet.current!.replaceChildren(document.importNode(p.svg, true));
        setAspect(p.aspect);
        setState("ready");
      } catch (e) {
        if (!cancelled) { setErr(String((e as Error).message ?? e)); setState("error"); }
      }
    })();
    return () => { cancelled = true; };
  }, [draft.id, name]);

  const fit = useCallback(() => {
    const el = wrap.current;
    if (!el) return;
    const w = el.clientWidth - 24, h = el.clientHeight - 24;
    const s = Math.min(w / SHEET_W, h / (SHEET_W / aspect));
    setView({ s, x: (el.clientWidth - SHEET_W * s) / 2, y: (el.clientHeight - (SHEET_W / aspect) * s) / 2 });
  }, [aspect]);

  useLayoutEffect(() => {
    if (state === "ready" && !fitted.current) { fit(); fitted.current = true; }
  }, [state, fit]);

  // balloon classes follow selection and flags
  useEffect(() => {
    if (state !== "ready" || !sheet.current) return;
    const flagged = new Set(draft.inspection.characteristics.filter((c) => !c.confidence.ready).map((c) => c.id));
    const hov = new Set(props.hoverCharIds ?? []);
    sheet.current.querySelectorAll<SVGGElement>("[data-balloon]").forEach((g) => {
      const cid = g.getAttribute("data-characteristic-id") ?? balloonToChar.get(g.getAttribute("data-balloon") ?? "");
      g.classList.toggle("sel", !!cid && cid === props.selectedCharId);
      g.classList.toggle("flag", !!cid && flagged.has(cid));
      g.classList.toggle("hov", !!cid && hov.has(cid));
    });
  }, [state, props.selectedCharId, draft.inspection.characteristics, balloonToChar, hovKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // wheel zoom around the cursor (non-passive so the page does not scroll)
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      setView((v) => {
        const s = Math.min(8, Math.max(0.1, v.s * Math.exp(-e.deltaY * 0.0015)));
        const k = s / v.s;
        return { s, x: mx - (mx - v.x) * k, y: my - (my - v.y) * k };
      });
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const onPointerDown = (e: React.PointerEvent) => {
    if ((e.target as HTMLElement).closest("button")) return;
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) > 3) { d.moved = true; setDragging(true); (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); }
    if (d.moved) setView((v) => ({ ...v, x: d.vx + dx, y: d.vy + dy }));
  };
  const onPointerUp = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    setDragging(false);
    if (d && !d.moved) {
      const g = (e.target as Element).closest?.("[data-balloon]");
      if (g) {
        const cid = g.getAttribute("data-characteristic-id") ?? balloonToChar.get(g.getAttribute("data-balloon") ?? "");
        if (cid) props.onSelectChar(cid);
      }
    }
  };

  const zoom = (k: number) => {
    const el = wrap.current!;
    const mx = el.clientWidth / 2, my = el.clientHeight / 2;
    setView((v) => { const s = Math.min(8, Math.max(0.1, v.s * k)); const f = s / v.s; return { s, x: mx - (mx - v.x) * f, y: my - (my - v.y) * f }; });
  };

  const sel = draft.inspection.characteristics.find((c) => c.id === props.selectedCharId) ?? null;
  const d = draft.drawing;
  const failedChecks = Object.entries(d.checks).filter(([, v]) => !v).map(([k]) => k);

  return (
    <>
      <div className="tabbody" style={{ overflow: "hidden" }}>
        <div
          ref={wrap}
          className={`drawing${dragging ? " dragging" : ""}`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerOver={(e) => { const g = (e.target as Element).closest?.("[data-balloon]"); if (g) props.onHoverChar?.(charOf(g)); }}
          onPointerOut={(e) => { if ((e.target as Element).closest?.("[data-balloon]")) props.onHoverChar?.(null); }}
          onDoubleClick={(e) => { if (!(e.target as Element).closest("[data-balloon]")) fit(); }}
        >
          <div
            ref={sheet}
            className="sheet"
            style={{
              width: SHEET_W, height: SHEET_W / aspect,
              transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})`,
              visibility: state === "ready" ? "visible" : "hidden",
            }}
          />
          {state === "loading" && <div className="viewer-msg">Loading drawing…</div>}
          {state === "error" && <div className="viewer-msg">Drawing failed to load: {err}</div>}
          <div className="drawing-tools">
            <button className="btn small icon" title="Zoom in" onClick={() => zoom(1.25)}>+</button>
            <button className="btn small icon" title="Zoom out" onClick={() => zoom(0.8)}>−</button>
            <button className="btn small" title="Fit sheet (double-click)" onClick={fit}>Fit</button>
            <span className="chip neutral num" style={{ alignSelf: "center" }}>{Math.round(view.s * 100)}%</span>
          </div>
          {sel && (
            <div className="drawing-sel">
              <span className="num" style={{ marginRight: 8 }}>#{charToBalloon.get(sel.id) ?? "—"} {sel.id}</span>
              {sel.description} <span className="num">{fmtTol(sel.plus, sel.minus)}</span> · {sel.gauge}
              <span style={{ marginLeft: 8 }}><ConfidenceChip c={sel.confidence} /></span>
            </div>
          )}
        </div>
      </div>
      <div className="tabfoot">
        <span>Sheet {d.sheet}</span>
        <span>Views: {d.views.join(", ")}</span>
        <span>{d.dimensions.filter((x) => x.balloon != null).length} balloons</span>
        <span>{failedChecks.length ? `Checks failed: ${failedChecks.join(", ")}` : "All drawing checks passed"}</span>
        <span style={{ marginLeft: "auto" }}>
          {!MOCK && [d.pdf_path, d.dxf_path, d.svg_path].filter(Boolean).map((p) => (
            <a key={p} style={{ marginLeft: 10 }} href={`${(import.meta.env.VITE_API_BASE as string | undefined) ?? "/api"}/files/${encodeURIComponent(draft.id)}/${encodeURIComponent(fileName(p))}`} target="_blank" rel="noreferrer">
              {fileName(p).split(".").pop()?.toUpperCase()}
            </a>
          ))}
        </span>
      </div>
    </>
  );
}
