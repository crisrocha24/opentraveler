import { useCallback, useEffect, useRef, useState } from "react";
import { MOCK, setUser } from "./api";
import { PartsList } from "./screens/PartsList";
import { DraftReview } from "./screens/DraftReview";

function useHash(): string {
  const [h, setH] = useState(location.hash);
  useEffect(() => {
    const on = () => setH(location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return h;
}

const REVIEWER_KEY = "mfgr.reviewer";

function loadReviewer(): string {
  try { return localStorage.getItem(REVIEWER_KEY) || "engineer"; } catch { return "engineer"; }
}

type Theme = "system" | "light" | "dark";
const THEME_KEY = "mfgr.theme";
function loadTheme(): Theme {
  try { const t = localStorage.getItem(THEME_KEY); return t === "light" || t === "dark" ? t : "system"; } catch { return "system"; }
}
function applyTheme(t: Theme) {
  if (t === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  window.dispatchEvent(new Event("themechange"));
}

// set before first paint so there is no light flash in dark mode
{ const t = loadTheme(); if (t !== "system") document.documentElement.dataset.theme = t; }

export function App() {
  const [theme, setTheme] = useState<Theme>(loadTheme);
  useEffect(() => { applyTheme(theme); try { localStorage.setItem(THEME_KEY, theme); } catch { /* storage unavailable */ } }, [theme]);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = () => window.dispatchEvent(new Event("themechange"));
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  const hash = useHash();
  const m = /^#\/drafts\/([^/?]+)/.exec(hash);
  const draftId = m ? decodeURIComponent(m[1]) : null;
  const [reviewer, setReviewer] = useState(loadReviewer);
  setUser(reviewer); // sent as X-User and `user` on every API call
  const [toast, setToast] = useState<{ msg: string; err: boolean } | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const show = useCallback((msg: string, err = false) => {
    setToast({ msg, err });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), err ? 6000 : 2500);
  }, []);

  const saveReviewer = (v: string) => {
    setReviewer(v);
    try { localStorage.setItem(REVIEWER_KEY, v); } catch { /* storage unavailable */ }
  };

  return (
    <div className="app">
      <div className="appbar">
        <a href="#/" className="brand">Release review</a>
        {draftId && <span className="crumb">/ {draftId}</span>}
        <div className="spacer" />
        {MOCK && <span className="mode" title="Sample data, no backend">Sample data</span>}
        <button className="theme-toggle" title="Theme: system, light or dark"
          onClick={() => setTheme((t) => (t === "system" ? "light" : t === "light" ? "dark" : "system"))}>
          {theme === "system" ? "Theme: system" : theme === "light" ? "Theme: light" : "Theme: dark"}
        </button>
        <label className="who">
          Reviewer
          <input value={reviewer} onChange={(e) => saveReviewer(e.target.value)}
            onBlur={(e) => { if (!e.target.value.trim()) saveReviewer("engineer"); }}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter" || e.key === "Escape") (e.target as HTMLInputElement).blur(); }} />
        </label>
      </div>
      <div className="main">
        {draftId
          ? <DraftReview key={draftId} id={draftId} reviewer={reviewer.trim() || "engineer"} toast={show} />
          : <PartsList toast={show} />}
      </div>
      {toast && <div className={`toast${toast.err ? " err" : ""}`} role="status">{toast.msg}</div>}
    </div>
  );
}
