"""Review workflow: drafting, edits, answers, approval and release.

Rules enforced here (not in the UI):
- An engineer's edit makes that line ``ready=True`` with reason "engineer confirmed",
  and every changed field is written to the append-only audit table.
- Approval is refused while any line is flagged, unless the approver explicitly
  accepts that line, or while routing questions are open. The approval is signed
  with the user, a timestamp and a hash of the approved content.
- Only an approved draft whose content still matches the signed hash can be released.
- A released draft is frozen: any change goes into a new revision.
"""

from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from mfgr import pipeline
from mfgr.api.carbon import CarbonConfig, basic_release, make_backend, release_fn
from mfgr.api.store import FrozenDraft, NotFound, Store, content_hash, now
from mfgr.carbon.base import CarbonBackend
from mfgr.model import Confidence, Draft, DraftStatus, PartInput, ReleaseResult

ENGINEER_CONFIRMED = "engineer confirmed"

OP_FIELDS = {"work_center_id", "process_id", "description", "setup_min", "run_min_per_part",
             "machine_min_per_part", "feature_ids", "inspection_characteristic_ids"}
CHAR_FIELDS = {"feature_id", "description", "nominal", "plus", "minus", "unit", "gauge",
               "sampling", "operation_seq", "critical"}
NON_NEGATIVE = {"setup_min", "run_min_per_part", "machine_min_per_part", "plus", "minus"}
# answers that change the part, and therefore the routing, inspection and drawing
ANSWER_FIELDS = {"material", "quantity", "finish", "description", "revision"}


class Conflict(Exception):
    """Action not allowed in the draft's current state (HTTP 409)."""

    def __init__(self, message: str, detail: Any = None):
        super().__init__(message)
        self.detail = detail if detail is not None else message


class Invalid(ValueError):
    """Bad input (HTTP 422)."""


@dataclass
class Service:
    store: Store
    data_dir: Path
    stages: pipeline.Stages = field(default_factory=lambda: pipeline.DEFAULT_STAGES)
    carbon: CarbonConfig = field(default_factory=CarbonConfig.from_env)
    backend_factory: Callable[[CarbonConfig], CarbonBackend] = make_backend
    #: release(draft, backend) -> ReleaseResult; None = mfgr.carbon's release, else the local sequence
    release_impl: Callable[..., ReleaseResult] | None = None
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def __post_init__(self):
        self.data_dir = Path(self.data_dir)
        (self.data_dir / "drafts").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "uploads").mkdir(parents=True, exist_ok=True)

    # ---------- paths ----------

    def draft_dir(self, draft_id: str) -> Path:
        if not draft_id or any(c in draft_id for c in "/\\.") :
            raise NotFound(draft_id)
        return self.data_dir / "drafts" / draft_id

    def upload_path(self, sub_id: str, filename: str) -> Path:
        safe = "".join(c for c in Path(filename).name if c.isalnum() or c in "-_.") or "part.step"
        d = self.data_dir / "uploads" / sub_id
        d.mkdir(parents=True, exist_ok=True)
        return d / safe

    def startup(self) -> None:
        self.store.fail_stale()
        for row in self.store.list_drafts():
            if row["status"] == DraftStatus.releasing.value:
                d = self.store.get_draft(row["id"])
                self.store.save_draft(d.model_copy(update={"status": DraftStatus.failed}))
                self.store.audit(d.id, "system", "release_failed", "status", "releasing", "failed")

    # ---------- drafting ----------

    def run_submission(self, sub_id: str, part: PartInput, actor: str) -> None:
        """Background task: run the pipeline for an uploaded STEP file."""
        self.store.set_submission(sub_id, "running")
        try:
            draft = pipeline.run(part, self.draft_dir(sub_id), self.stages, draft_id=sub_id)
        except Exception as e:  # noqa: BLE001 - surfaced through the submission
            self.store.set_submission(sub_id, "failed", str(e))
            return
        with self.store.tx():
            self.store.insert_draft(draft)
            self.store.audit(draft.id, actor, "drafted", None, None,
                             {"part": part.model_dump(mode="json"), "flags": len(flags(draft))})
            self.store.set_submission(sub_id, "done")

    # ---------- edits ----------

    def _editable(self, draft_id: str, actor: str) -> Draft:
        """The draft to apply a change to: itself, or a new revision if it is frozen."""
        d = self.store.get_draft(draft_id)
        meta = self.store.draft_meta(draft_id)
        if meta["superseded_by"]:
            raise Conflict(f"draft {draft_id} was superseded by {meta['superseded_by'][-1]}; edit that one")
        if d.status == DraftStatus.releasing:
            raise Conflict("draft is being released; wait for the release job to finish")
        if d.status == DraftStatus.released:
            return self.store.new_revision(d, actor)
        if d.status == DraftStatus.approved or (d.status == DraftStatus.failed and d.approved_by):
            self.store.audit(d.id, actor, "approval_revoked", "approved_by", d.approved_by, None)
            self.store.clear_approval(d.id)
            d = d.model_copy(update={"approved_by": None, "approved_at": None})
        return d.model_copy(update={"status": DraftStatus.in_review})

    def _copy_files(self, src_id: str, dst_id: str) -> None:
        src, dst = self.draft_dir(src_id), self.draft_dir(dst_id)
        if src.exists() and not dst.exists():
            shutil.copytree(src, dst)

    def _confirm(self, conf: Confidence) -> Confidence:
        return conf.model_copy(update={"ready": True, "reasons": [ENGINEER_CONFIRMED]})

    def _apply_fields(self, obj, changes: dict, allowed: set[str]) -> dict:
        bad = set(changes) - allowed
        if bad:
            raise Invalid(f"fields not editable: {sorted(bad)}; editable: {sorted(allowed)}")
        for k in NON_NEGATIVE & set(changes):
            v = changes[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise Invalid(f"{k} must be a non-negative number")
        diffs = {}
        for k, v in changes.items():
            old = getattr(obj, k)
            old_j = old.model_dump(mode="json") if hasattr(old, "model_dump") else old
            if old_j != v:
                diffs[k] = (old_j, v)
        return diffs

    def edit_operation(self, draft_id: str, seq: int, changes: dict, actor: str) -> Draft:
        with self._lock, self.store.tx():
            d = self._editable(draft_id, actor)
            ops = list(d.routing.operations)
            idx = next((i for i, o in enumerate(ops) if o.seq == seq), None)
            if idx is None:
                raise NotFound(f"operation {seq}")
            op = ops[idx]
            if "work_center_id" in changes and "process_id" not in changes:
                wc = self._work_center(changes["work_center_id"])
                if wc is not None:
                    changes = {**changes, "process_id": wc.process_id}
            diffs = self._apply_fields(op, changes, OP_FIELDS)
            try:
                new_op = op.model_validate({**op.model_dump(mode="json"),
                                            **{k: v for k, (_, v) in diffs.items()}})
            except Exception as e:  # pydantic validation
                raise Invalid(str(e)) from e
            new_op = new_op.model_copy(update={"confidence": self._confirm(op.confidence)})
            ops[idx] = new_op
            d = d.model_copy(update={"routing": d.routing.model_copy(update={"operations": ops})})
            return self._record_edit(d, draft_id, actor, f"routing.operations[{seq}]", diffs,
                                     op.confidence, new_op.confidence)

    def edit_characteristic(self, draft_id: str, char_id: str, changes: dict, actor: str) -> Draft:
        with self._lock, self.store.tx():
            d = self._editable(draft_id, actor)
            chars = list(d.inspection.characteristics)
            idx = next((i for i, c in enumerate(chars) if c.id == char_id), None)
            if idx is None:
                raise NotFound(f"characteristic {char_id}")
            ch = chars[idx]
            diffs = self._apply_fields(ch, changes, CHAR_FIELDS)
            try:
                new_ch = ch.model_validate({**ch.model_dump(mode="json"),
                                            **{k: v for k, (_, v) in diffs.items()}})
            except Exception as e:
                raise Invalid(str(e)) from e
            new_ch = new_ch.model_copy(update={"confidence": self._confirm(ch.confidence)})
            chars[idx] = new_ch
            d = d.model_copy(update={"inspection": d.inspection.model_copy(update={"characteristics": chars})})
            d = self._record_edit(d, draft_id, actor, f"inspection.characteristics[{char_id}]", diffs,
                                  ch.confidence, new_ch.confidence)
            if diffs:
                d = self._redraw(d, actor)
            return d

    def _record_edit(self, d: Draft, orig_id: str, actor: str, path: str, diffs: dict,
                     old_conf: Confidence, new_conf: Confidence) -> Draft:
        if d.id != orig_id:
            self._copy_files(orig_id, d.id)
        at = now()
        edits = list(d.edits)
        for k, (old, new) in diffs.items():
            self.store.audit(d.id, actor, "edit", f"{path}.{k}", old, new, at=at)
            edits.append({"at": at, "by": actor, "field": f"{path}.{k}", "old": old, "new": new})
        if old_conf != new_conf:
            self.store.audit(d.id, actor, "confirm", f"{path}.confidence",
                             old_conf.model_dump(mode="json"), new_conf.model_dump(mode="json"), at=at)
        d = d.model_copy(update={"edits": edits})
        self.store.save_draft(d)
        return d

    def _redraw(self, d: Draft, actor: str) -> Draft:
        try:
            drawing = pipeline.redraw(d, self.draft_dir(d.id), self.stages)
        except Exception as e:  # noqa: BLE001 - keep the old drawing, flag it
            conf = d.drawing.confidence.model_copy(update={
                "ready": False, "reasons": [f"drawing not regenerated after inspection edit: {e}"]})
            drawing = d.drawing.model_copy(update={"confidence": conf})
        self.store.audit(d.id, actor, "redraw", "drawing", None, drawing.confidence.model_dump(mode="json"))
        d = d.model_copy(update={"drawing": drawing})
        self.store.save_draft(d)
        return d

    def _work_center(self, wc_id: str):
        try:
            shop = self.stages.shop()
        except Exception:  # noqa: BLE001 - shop lookup is a convenience only
            return None
        return next((w for w in shop.work_centers if w.id == wc_id), None)

    # ---------- answers ----------

    def answer(self, draft_id: str, answers: dict, actor: str) -> Draft:
        bad = set(answers) - ANSWER_FIELDS
        if bad:
            raise Invalid(f"unknown answers {sorted(bad)}; answerable: {sorted(ANSWER_FIELDS)}")
        if "quantity" in answers:
            q = answers["quantity"]
            if not isinstance(q, int) or isinstance(q, bool) or q < 1:
                raise Invalid("quantity must be a positive integer")
        with self._lock, self.store.tx():
            d = self._editable(draft_id, actor)
            if d.id != draft_id:
                self._copy_files(draft_id, d.id)
            changed = {k: (getattr(d.part, k), v) for k, v in answers.items() if getattr(d.part, k) != v}
            part = d.part.model_copy(update={k: v for k, (_, v) in changed.items()})
            at = now()
            edits = list(d.edits)
            for k, (old, new) in changed.items():
                self.store.audit(d.id, actor, "answer", f"part.{k}", old, new, at=at)
                edits.append({"at": at, "by": actor, "field": f"part.{k}", "old": old, "new": new})
            d = d.model_copy(update={"part": part, "edits": edits})
            if changed:
                before = len(flags(d))
                try:
                    new = pipeline.redraft(d, self.draft_dir(d.id), self.stages)
                except pipeline.PipelineError as e:
                    raise Conflict(f"re-draft failed: {e}") from e
                d = new.model_copy(update={"status": DraftStatus.in_review})
                self.store.audit(d.id, actor, "redraft", "routing,inspection,drawing",
                                 {"flags": before}, {"flags": len(flags(d)),
                                                     "questions": d.routing.questions})
            self.store.save_draft(d)
            return d

    # ---------- approval ----------

    def approve(self, draft_id: str, user: str, accept: list[str] | None = None) -> Draft:
        user = (user or "").strip()
        if not user:
            raise Invalid("approval needs the approver's name")
        accept = list(dict.fromkeys(accept or []))
        with self._lock, self.store.tx():
            d = self.store.get_draft(draft_id)
            if self.store.draft_meta(draft_id)["superseded_by"]:
                raise Conflict("draft was superseded by a newer revision")
            if d.status not in (DraftStatus.drafted, DraftStatus.in_review):
                raise Conflict(f"cannot approve a draft that is {d.status.value}")
            open_flags = [f for f in flags(d) if f["ref"] not in accept or not f["acceptable"]]
            unknown = set(accept) - {f["ref"] for f in flags(d)}
            if unknown:
                raise Invalid(f"accepted refs are not flagged lines: {sorted(unknown)}")
            if open_flags:
                raise Conflict("draft has flagged lines; edit them or accept them explicitly",
                               {"message": "draft has flagged lines", "flags": open_flags})
            at = now()
            for ref in accept:
                self.store.audit(d.id, user, "accept", ref, None, "accepted as drafted", at=at)
            d = d.model_copy(update={"status": DraftStatus.approved, "approved_by": user, "approved_at": at})
            sha = content_hash(d)
            self.store.record_approval(d.id, user, at, sha, accept)
            self.store.audit(d.id, user, "approve", "status", "in_review", "approved", at=at)
            self.store.audit(d.id, user, "sign", "content_sha256", None, sha, at=at)
            self.store.save_draft(d)
            return d

    # ---------- release ----------

    def request_release(self, draft_id: str, user: str) -> str:
        user = (user or "").strip()
        if not user:
            raise Invalid("release needs the requesting user's name")
        with self._lock, self.store.tx():
            d = self.store.get_draft(draft_id)
            appr = self.store.get_approval(draft_id)
            retry = d.status == DraftStatus.failed and d.approved_by
            if d.status != DraftStatus.approved and not retry:
                raise Conflict(f"only an approved draft can be released (draft is {d.status.value})")
            if appr is None or appr["content_sha256"] != content_hash(d):
                raise Conflict("draft content no longer matches the signed approval; approve again")
            job_id = self.store.add_job(d.id, self.carbon.backend, user)
            self.store.audit(d.id, user, "release_requested", "status", d.status.value, "releasing")
            self.store.save_draft(d.model_copy(update={"status": DraftStatus.releasing}))
            return job_id

    def run_release(self, job_id: str) -> None:
        """Background task: push the approved draft into Carbon."""
        job = self.store.get_job(job_id)
        d = self.store.get_draft(job["draft_id"])
        self.store.set_job(job_id, "running")
        try:
            backend = self.backend_factory(self.carbon)
            fn = self.release_impl or release_fn()
            if fn is basic_release:
                result = basic_release(d, backend, self._shop_or_none())
            else:
                result = fn(d, backend)
            if not isinstance(result, ReleaseResult):
                result = ReleaseResult.model_validate(result)
        except Exception as e:  # noqa: BLE001 - reported in the job
            result = ReleaseResult(draft_id=d.id, ok=False, error=f"{type(e).__name__}: {e}")
        ok = result.ok and not result.readback_diff
        with self._lock, self.store.tx():
            status = DraftStatus.released if ok else DraftStatus.failed
            self.store.save_draft(d.model_copy(update={"status": status}))
            self.store.audit(d.id, "system", "released" if ok else "release_failed", "status",
                             "releasing", status.value)
            self.store.set_job(job_id, "done" if ok else "failed", result.model_dump(mode="json"),
                               None if ok else (result.error or "read-back differs from the draft"))

    def _shop_or_none(self):
        try:
            return self.stages.shop()
        except Exception:  # noqa: BLE001
            return None


# ---------- flags ----------

def flags(d: Draft) -> list[dict]:
    """Everything the engineer must look at before approval."""
    out: list[dict] = []
    for q_i, q in enumerate(d.routing.questions):
        out.append({"ref": f"question:{q_i}", "kind": "question", "label": q, "reasons": [q],
                    "acceptable": False})
    for o in d.routing.operations:
        if not o.confidence.ready:
            out.append({"ref": f"op:{o.seq}", "kind": "operation", "seq": o.seq,
                        "label": f"Op {o.seq} {o.description}", "score": o.confidence.score,
                        "reasons": o.confidence.reasons or ["not marked ready"], "acceptable": True})
    for c in d.inspection.characteristics:
        if not c.confidence.ready:
            out.append({"ref": f"char:{c.id}", "kind": "characteristic", "char_id": c.id,
                        "label": f"{c.id} {c.description}", "score": c.confidence.score,
                        "reasons": c.confidence.reasons or ["not marked ready"], "acceptable": True})
    if not d.drawing.confidence.ready:
        out.append({"ref": "drawing", "kind": "drawing", "label": "Drawing",
                    "score": d.drawing.confidence.score,
                    "reasons": d.drawing.confidence.reasons or ["not marked ready"], "acceptable": True})
    return out
