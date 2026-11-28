"""Release an approved draft into Carbon and prove it landed (synchronous path).

``release(draft, backend, shop=None)`` runs the same steps, in the same order,
as the durable queue (:data:`mfgr.carbon.queue.STEPS`):

    ensure_shop -> upsert_part -> check_current -> draft_make_method
    -> replace_inspection_plan -> replace_operations -> activate (last) -> read_back

then diffs the read-back against the draft with the queue's own
:func:`~mfgr.carbon.queue.diff_readback` (plus two structural checks). An empty
diff is the only success. It works with any :class:`CarbonBackend` whose
``read_back`` has the shared shape (HttpBackend, DbBackend, the API's InMemoryBackend).

Idempotent: ``check_current`` reads what Carbon has live; if that already equals
the draft, no writing step runs. A changed draft goes into a new Draft method
version that then replaces the Active one (the old version is archived, not
edited).

Use :func:`mfgr.carbon.queue.release_via_queue` when a release must survive a
crash mid-way; this function is the in-process equivalent without the queue.
"""

from __future__ import annotations

from typing import Any

from mfgr.carbon.base import CarbonBackend
from mfgr.carbon.queue import diff_readback
from mfgr.model import Draft, DraftStatus, ReleaseResult, ShopConfig

RELEASABLE = {DraftStatus.approved, DraftStatus.releasing, DraftStatus.released}


CARBON_TIME_DP = 2  # methodOperation setupTime/laborTime/machineTime are NUMERIC(.., 2)


def at_carbon_precision(draft: Draft) -> Draft:
    """The draft as Carbon can store it: operation times rounded to Carbon's scale, so a
    3-decimal estimate is not reported as a read-back difference (or a needless new version)."""
    ops = [o.model_copy(update={f: round(getattr(o, f), CARBON_TIME_DP)
                                for f in ("setup_min", "run_min_per_part", "machine_min_per_part")})
           for o in draft.routing.operations]
    return draft.model_copy(update={"routing": draft.routing.model_copy(update={"operations": ops})})


def diff(draft: Draft, readback: dict, wc_map: dict[str, str]) -> list[str]:
    """Differences between the draft and Carbon's read-back. Empty == identical."""
    draft = at_carbon_precision(draft)
    out = diff_readback(draft, readback, wc_map)
    seqs = [o.get("seq") for o in readback.get("operations") or []]
    want = sorted(o.seq for o in draft.routing.operations)
    if seqs != want and not out:
        out.append(f"operation order {seqs} != {want}")
    plan_id = readback.get("inspection_plan_id")
    for o in readback.get("operations") or []:
        if o.get("operation_type") == "Inspection" and (
            not o.get("inspection_document_id") or o.get("inspection_document_id") != plan_id
        ):
            out.append(f"op {o.get('seq')}: inspection operation not linked to the Active inspection plan")
    return out


def preflight(draft: Draft, shop: ShopConfig | None) -> list[str]:
    """Reasons the draft must not be released yet. Empty == releasable."""
    errs: list[str] = []
    retry = draft.status == DraftStatus.failed and draft.approved_by
    if draft.status not in RELEASABLE and not retry:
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


def _shop_for(backend: CarbonBackend, shop: ShopConfig | None) -> ShopConfig | None:
    if shop is not None:
        return shop
    shop = getattr(backend, "shop", None)
    if shop is not None:
        return shop
    try:
        from mfgr.pipeline import load_shop

        return load_shop()
    except Exception:  # noqa: BLE001 - reported by preflight as "no shop config"
        return None


def release(draft: Draft, backend: CarbonBackend, shop: ShopConfig | None = None) -> ReleaseResult:
    shop = _shop_for(backend, shop)
    res = ReleaseResult(draft_id=draft.id, ok=False)
    errs = preflight(draft, shop)
    if errs:
        res.error = "; ".join(errs)
        return res
    hook = getattr(backend, "set_release_context", None)
    calls = 0
    out: dict[str, Any] = {}
    step = "ensure_shop"
    try:
        if hook is not None:
            hook(draft_id=draft.id, shop=shop, inspection_plan_id=None)
        wc_map = backend.ensure_shop(shop); calls += 1
        step = "upsert_part"
        item_id = backend.upsert_part(draft.part); calls += 1
        res.carbon_item_id = item_id

        step = "check_current"
        live = backend.read_back(item_id); calls += 1
        if live.get("make_method_id") and not diff(draft, live, wc_map):
            res.carbon_make_method_id = live.get("make_method_id")
            res.carbon_operation_ids = list(live.get("operation_ids") or [])
            res.carbon_inspection_plan_id = live.get("inspection_plan_id")
            res.calls, res.ok = calls, True
            return res

        step = "draft_make_method"
        mm_id = backend.draft_make_method(item_id); calls += 1
        step = "replace_inspection_plan"
        plan_id = backend.replace_inspection_plan(item_id, list(draft.inspection.characteristics)); calls += 1
        if hook is not None:
            hook(draft_id=draft.id, shop=shop, inspection_plan_id=plan_id)
        step = "replace_operations"
        ops = sorted(draft.routing.operations, key=lambda o: o.seq)
        out["op_ids"] = backend.replace_operations(mm_id, ops, wc_map); calls += 1
        step = "activate"
        backend.activate(mm_id, plan_id); calls += 1
        step = "read_back"
        after = backend.read_back(item_id); calls += 1
    except Exception as e:  # surfaced to the reviewer, never swallowed
        res.calls = calls
        res.error = f"{step}: {type(e).__name__}: {e}"
        return res

    res.calls = calls
    res.carbon_make_method_id = after.get("make_method_id")
    res.carbon_operation_ids = list(after.get("operation_ids") or out.get("op_ids") or [])
    res.carbon_inspection_plan_id = after.get("inspection_plan_id")
    res.readback_diff = diff(draft, after, wc_map)
    res.ok = not res.readback_diff
    if not res.ok:
        res.error = f"read-back differs from the draft ({len(res.readback_diff)} differences)"
    return res
