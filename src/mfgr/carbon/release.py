"""Release an approved draft into Carbon and prove it landed.

``release(draft, backend, shop=...)`` runs the backend steps in Carbon's order
(shop -> part -> Draft method -> operations -> inspection plan -> activate last),
then reads the records back and diffs them against the draft. An empty diff is
the only success.

Idempotent: before writing anything it reads back what Carbon already holds for
the part. If that already equals the draft, nothing is written and the existing
ids are returned. A changed draft goes into a new Draft method version, which
then replaces the Active one (the old version is archived, not edited).
"""

from __future__ import annotations

import math
from typing import Any

from mfgr.carbon.base import CarbonBackend
from mfgr.model import Draft, DraftStatus, ReleaseResult, ShopConfig

RELEASABLE = {DraftStatus.approved, DraftStatus.releasing, DraftStatus.released}
FLOAT_TOL = 1e-6


def _close(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=FLOAT_TOL, abs_tol=FLOAT_TOL)


def expected(draft: Draft) -> dict:
    """The draft in the same normalized shape as ``CarbonBackend.read_back``."""
    return {
        "item": {
            "part_number": draft.part.part_number,
            "revision": draft.part.revision,
            "name": (draft.part.description or draft.part.part_number).strip(),
        },
        "operations": [
            {
                "seq": op.seq,
                "work_center_id": op.work_center_id,
                "process_id": op.process_id,
                "description": op.description,
                "setup_min": op.setup_min,
                "run_min_per_part": op.run_min_per_part,
                "machine_min_per_part": op.machine_min_per_part,
                "feature_ids": list(op.feature_ids),
                "inspection_characteristic_ids": list(op.inspection_characteristic_ids),
            }
            for op in sorted(draft.routing.operations, key=lambda o: o.seq)
        ],
        "characteristics": [
            {
                "id": c.id,
                "description": c.description,
                "nominal": c.nominal,
                "plus": c.plus,
                "minus": c.minus,
                "unit": c.unit,
                "gauge": c.gauge,
                "sampling": {"kind": c.sampling.kind,
                             "n": c.sampling.n if c.sampling.kind == "every_n" else None,
                             "aql": c.sampling.aql if c.sampling.kind == "aql" else None},
            }
            for c in draft.inspection.characteristics
        ],
    }


def diff(draft: Draft, readback: dict) -> list[str]:
    """Human-readable differences between the draft and Carbon's read-back. Empty == identical."""
    want = expected(draft)
    out: list[str] = []
    item = readback.get("item") or {}
    for k, v in want["item"].items():
        if item.get(k) != v:
            out.append(f"item.{k}: carbon={item.get(k)!r} draft={v!r}")

    mm = readback.get("make_method")
    if not mm or mm.get("status") != "Active":
        out.append(f"make_method: no Active version (carbon={mm!r})")

    have_ops = readback.get("operations") or []
    if len(have_ops) != len(want["operations"]):
        out.append(f"operations: carbon has {len(have_ops)}, draft has {len(want['operations'])}")
    for i, (h, w) in enumerate(zip(have_ops, want["operations"])):
        tag = f"op[{i}] seq {w['seq']}"
        for k, v in w.items():
            hv = h.get(k)
            same = _close(hv, v) if k.endswith("_min") or k.endswith("_per_part") else hv == v
            if not same:
                out.append(f"{tag}.{k}: carbon={hv!r} draft={v!r}")
        if h.get("operation_type") == "Inspection":
            plan = readback.get("inspection_plan") or {}
            if not h.get("inspection_plan_id") or h.get("inspection_plan_id") != plan.get("carbon_id"):
                out.append(f"{tag}: inspection operation not linked to the Active inspection plan")

    plan = readback.get("inspection_plan")
    have_chars = (plan or {}).get("characteristics") or []
    if plan is None or plan.get("status") != "Active":
        out.append("inspection_plan: no Active version")
    if len(have_chars) != len(want["characteristics"]):
        out.append(f"characteristics: carbon has {len(have_chars)}, draft has {len(want['characteristics'])}")
    for h, w in zip(have_chars, want["characteristics"]):
        tag = f"char {w['id']}"
        for k in ("id", "description", "unit"):
            if h.get(k) != w[k]:
                out.append(f"{tag}.{k}: carbon={h.get(k)!r} draft={w[k]!r}")
        for k in ("nominal", "plus", "minus"):
            if not _close(h.get(k), w[k]):
                out.append(f"{tag}.{k}: carbon={h.get(k)!r} draft={w[k]!r}")
        if (h.get("gauge") or "").lower() != w["gauge"].lower():
            out.append(f"{tag}.gauge: carbon={h.get('gauge')!r} draft={w['gauge']!r}")
        hs, ws = h.get("sampling") or {}, w["sampling"]
        if hs.get("kind") != ws["kind"] or hs.get("n") != ws["n"] or not _close(hs.get("aql"), ws["aql"]):
            out.append(f"{tag}.sampling: carbon={hs!r} draft={ws!r}")
    return out


def _ids(readback: dict) -> tuple[str | None, list[str], str | None]:
    mm = readback.get("make_method") or {}
    plan = readback.get("inspection_plan") or {}
    return mm.get("carbon_id"), [o["carbon_id"] for o in readback.get("operations") or []], plan.get("carbon_id")


def preflight(draft: Draft, shop: ShopConfig | None) -> list[str]:
    """Reasons the draft must not be released yet. Empty == releasable."""
    errs: list[str] = []
    if draft.status not in RELEASABLE:
        errs.append(f"draft status is {draft.status.value}; only an approved draft is released")
    if draft.routing.questions:
        errs.append("routing has open questions: " + "; ".join(draft.routing.questions))
    if not draft.routing.operations:
        errs.append("routing has no operations")
    if (draft.routing.part_number, draft.routing.revision) != (draft.part.part_number, draft.part.revision):
        errs.append("routing is for a different part/revision")
    if (draft.inspection.part_number, draft.inspection.revision) != (draft.part.part_number, draft.part.revision):
        errs.append("inspection plan is for a different part/revision")
    if shop is None:
        errs.append("no shop config given")
    else:
        wcs = {wc.id: wc for wc in shop.work_centers}
        for op in draft.routing.operations:
            wc = wcs.get(op.work_center_id)
            if wc is None:
                errs.append(f"op {op.seq}: work center {op.work_center_id!r} is not in the shop")
            elif wc.process_id != op.process_id:
                errs.append(f"op {op.seq}: process {op.process_id!r} is not run at {op.work_center_id!r}")
    return errs


def release(draft: Draft, backend: CarbonBackend, shop: ShopConfig | None = None) -> ReleaseResult:
    shop = shop if shop is not None else getattr(backend, "shop", None)
    res = ReleaseResult(draft_id=draft.id, ok=False)
    errs = preflight(draft, shop)
    if errs:
        res.error = "; ".join(errs)
        return res
    step = "ensure_shop"
    try:
        wc_map = backend.ensure_shop(shop)
        res.calls += 1
        step = "upsert_part"
        item_id = backend.upsert_part(draft.part)
        res.calls += 1
        res.carbon_item_id = item_id

        step = "read_back (before)"
        before = backend.read_back(item_id)
        res.calls += 1
        if not diff(draft, before):
            res.carbon_make_method_id, res.carbon_operation_ids, res.carbon_inspection_plan_id = _ids(before)
            res.ok = True
            return res

        step = "draft_make_method"
        mm_id = backend.draft_make_method(item_id)
        res.calls += 1
        res.carbon_make_method_id = mm_id
        step = "replace_operations"
        ops = sorted(draft.routing.operations, key=lambda o: o.seq)
        res.carbon_operation_ids = backend.replace_operations(mm_id, ops, wc_map)
        res.calls += 1
        step = "replace_inspection_plan"
        plan_id = backend.replace_inspection_plan(item_id, list(draft.inspection.characteristics))
        res.calls += 1
        res.carbon_inspection_plan_id = plan_id
        step = "activate"
        backend.activate(mm_id, plan_id)
        res.calls += 1
        step = "read_back"
        after = backend.read_back(item_id)
        res.calls += 1
    except Exception as e:  # surfaced to the reviewer, never swallowed
        res.error = f"{step}: {type(e).__name__}: {e}"
        return res

    res.readback_diff = diff(draft, after)
    res.ok = not res.readback_diff
    if not res.ok:
        res.error = "Carbon read-back differs from the draft"
    return res
