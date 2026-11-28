"""Automated reviewer: approves every draft (so release is exercised) and counts
what a human reviewer would have had to look at."""

from __future__ import annotations

from datetime import datetime, timezone

REVIEWER = "testbench-reviewer"


def flags(draft) -> list[dict]:
    out = []
    for o in draft.routing.operations:
        if not o.confidence.ready:
            out.append({"where": f"op {o.seq}", "reasons": o.confidence.reasons or ["not ready"]})
    for c in draft.inspection.characteristics:
        if not c.confidence.ready:
            out.append({"where": f"char {c.id}", "reasons": c.confidence.reasons or ["not ready"]})
    if not draft.drawing.confidence.ready:
        out.append({"where": "drawing", "reasons": draft.drawing.confidence.reasons or ["not ready"]})
    for q in draft.routing.questions:
        out.append({"where": "question", "reasons": [q]})
    return out


def line_count(draft) -> int:
    return len(draft.routing.operations) + len(draft.inspection.characteristics) + 1


def approve(draft):
    from mfgr.model import DraftStatus

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return draft.model_copy(update={"status": DraftStatus.approved, "approved_by": REVIEWER, "approved_at": now})
