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

export function App() {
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
