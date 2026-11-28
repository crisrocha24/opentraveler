"""Carbon API v1 backend (production path).

Every call is ``POST {base_url}/api/v1/{module}/{operation}`` with the JSON body
``{"args": {...}}`` and ``Authorization: Bearer crbn_...``. Operation names and
argument fields are interface facts read from Carbon's published operation list;
none of Carbon's code is used here.

Design points:

* **Rate limits.** Carbon allows 20 requests/min per key and 60/min per company.
  A token bucket (default 18/min, burst 1) keeps us under the per-key limit in
  any 60 s window. A 429 pauses the bucket for ``Retry-After`` seconds.
* **Retries.** 429 is always retried (the request was refused, nothing ran).
  Reads and idempotent writes (update by id, delete, activate) are retried with
  backoff on 5xx, timeouts and dropped connections. A *create* that fails in a
  way where it may have run (5xx, timeout, connection dropped after sending)
  is never blindly resent: it raises :class:`CarbonAmbiguousWrite`, and the
  method that issued it looks the record up again before creating.
* **Idempotency.** Calls are not transactional, so every method is
  lookup-then-create: a part by part number + revision, the Draft make-method
  version by status, operations by Op No (``order``) inside the Draft method,
  our inspection plan by its name, characteristics by label. If the customer
  defines a custom field for it (``draft_id_custom_field``), our draft id is
  also written into the part's and operations' ``customFields`` as an audit
  trail; correctness never depends on it.
* **Draft first, activate last.** Operations and characteristics are written
  into Draft versions, verified by reading them back, and only then activated.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import random
import threading
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from mfgr.carbon.base import CarbonBackend
from mfgr.carbon.mapping import CarbonMapping, approval_record, load_mapping
from mfgr.model import Characteristic, Operation, PartInput, SamplingRule, ShopConfig

log = logging.getLogger(__name__)

HTTP_NOT_WRITTEN = (
    "stock line: not written over the API yet (items/createMethodMaterial is not in our checked "
    "operation table); add the material on the make method in Carbon",
    "documents: drawing and STEP are not attached over the API (an API key cannot upload files); "
    "attach them in Carbon's item Files tab",
)
"""What a release over the API leaves for a person, reported in every result."""

PLAN_NAME = "Routing inspection plan (mfgr)"
"""Name of the inspection plan we own on each item (Carbon may also auto-create
its own plan from a model's PMI; the name keeps the two apart)."""

# ---------------------------------------------------------------- errors


class CarbonError(Exception):
    """Base class for every failure raised by this backend."""


class CarbonConfigError(CarbonError):
    """Our input cannot be mapped onto the customer's Carbon (e.g. a missing work center)."""


class CarbonApiError(CarbonError):
    """Carbon answered with a refusal (4xx), or retries ran out."""

    def __init__(self, op: str, status: int | None, message: str, category: str | None = None,
                 body: Any = None):
        self.op = op
        self.status = status
        self.category = category
        self.message = message
        self.body = body
        where = f"HTTP {status}" if status is not None else "no response"
        cat = f" {category}" if category else ""
        super().__init__(f"Carbon call {op} failed ({where}{cat}): {message}")


class CarbonRetriesExhausted(CarbonApiError):
    """Transient failures (429/5xx/network) persisted past the retry budget."""


class CarbonAmbiguousWrite(CarbonError):
    """A non-idempotent write failed after it may have been applied."""

    def __init__(self, op: str, cause: str):
        self.op = op
        self.cause = cause
        super().__init__(f"Carbon call {op} may or may not have been applied: {cause}")


class CarbonVerifyError(CarbonError):
    """Records read back after a write do not match what was written."""


# ---------------------------------------------------------------- request models
# Field names and enums from Carbon's operation inputs. ``extra="forbid"`` so a
# typo on our side fails here, not as a silent no-op in Carbon.

Factor = Literal[
    "Hours/Piece", "Hours/100 Pieces", "Hours/1000 Pieces", "Minutes/Piece",
    "Minutes/100 Pieces", "Minutes/1000 Pieces", "Pieces/Hour", "Pieces/Minute",
    "Seconds/Piece", "Total Hours", "Total Minutes",
]
OperationType = Literal["Process", "Assembly", "Inspection", "Outside Processing"]
StepType = Literal["Value", "Measurement", "Checkbox", "Timestamp", "Person", "List", "File",
                   "Task", "Inspection"]
SamplingPlanType = Literal["All", "First", "Percentage", "AQL"]
InspectionLevel = Literal["I", "II", "III", "S1", "S2", "S3", "S4"]
Severity = Literal["Normal", "Tightened", "Reduced"]
CLIENT_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class GetPartsArgs(_Args):
    limit: int | None = None
    offset: int = 0
    search: str | None = None


class CreatePartArgs(_Args):
    id: str = Field(min_length=1, max_length=255)  # the part number
    revision: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    replenishmentSystem: Literal["Buy", "Make", "Buy and Make"]
    defaultMethodType: Literal["Purchase to Order", "Pull from Inventory", "Make to Order"]
    itemTrackingType: Literal["Inventory", "Non-Inventory", "Serial", "Batch"]
    unitOfMeasureCode: str = Field(min_length=1)
    lotSize: float | None = Field(default=None, ge=0)
    customFields: dict[str, Any] | None = None


class CreateRevisionArgs(_Args):
    type: Literal["Part", "Material", "Tool", "Consumable", "Service"] = "Part"
    copyFromId: str
    revision: str = Field(min_length=1)


class ItemIdArgs(_Args):
    itemId: str


class IdArgs(_Args):
    id: str


class CreateMethodVersionArgs(_Args):
    copyFromId: str = Field(min_length=1)
    version: float = Field(ge=0)


class MakeMethodIdArgs(_Args):
    makeMethodId: str


class MethodOperationArgs(_Args):
    makeMethodId: str
    order: float = Field(ge=0)
    operationOrder: Literal["After Previous", "With Previous"]
    operationType: OperationType
    processId: str = Field(min_length=1)
    workCenterId: str | None = None
    procedureId: str | None = None
    inspectionDocumentId: str | None = None
    description: str
    setupUnit: Factor | None = None
    setupTime: float | None = Field(default=None, ge=0)
    laborUnit: Factor | None = None
    laborTime: float | None = Field(default=None, ge=0)
    machineUnit: Factor | None = None
    machineTime: float | None = Field(default=None, ge=0)
    operationSupplierProcessId: str | None = None
    operationMinimumCost: float | None = Field(default=None, ge=0)
    operationUnitCost: float | None = Field(default=None, ge=0)
    operationLeadTime: float | None = Field(default=None, ge=0)
    customFields: dict[str, Any] | None = None
    id: str | None = None


class UpdateMethodOperationArgs(MethodOperationArgs):
    id: str


class UpsertInspectionDocumentArgs(_Args):
    partId: str = Field(min_length=1)
    name: str | None = None
    id: str | None = None


class CopyFromIdArgs(_Args):
    copyFromId: str


class _FeatureFields(_Args):
    description: str | None = None
    nominalValue: str | None = None
    tolerancePlus: str | None = None
    toleranceMinus: str | None = None
    unit: str | None = None
    type: StepType | None = None
    samplingPlanType: SamplingPlanType | None = None
    samplingSampleSize: int | None = Field(default=None, gt=0)
    samplingPercentage: float | None = Field(default=None, gt=0, le=100)
    samplingAql: float | None = Field(default=None, gt=0)
    samplingInspectionLevel: InspectionLevel | None = None
    samplingSeverity: Severity | None = None
    gaugeTypeId: str | None = None


class FeatureCreate(_FeatureFields):
    id: str | None = Field(default=None, pattern=CLIENT_ID_PATTERN)
    tempId: str | None = None
    pageNumber: int = Field(ge=1)
    label: str = Field(min_length=1)


class FeatureUpdate(_FeatureFields):
    id: str = Field(min_length=1)
    pageNumber: int | None = Field(default=None, ge=1)
    label: str | None = Field(default=None, min_length=1)


class FeaturesPayload(_Args):
    create: list[FeatureCreate] = Field(default_factory=list)
    update: list[FeatureUpdate] = Field(default_factory=list)
    delete: list[str] = Field(default_factory=list)


class SaveInspectionDocumentArgs(_Args):
    inspectionDocumentId: str
    features: FeaturesPayload | None = None


class InspectionDocumentIdArgs(_Args):
    inspectionDocumentId: str


class CreateProcessArgs(_Args):
    name: str = Field(min_length=1)
    processType: OperationType
    defaultStandardFactor: Factor | None = None
    completeAllOnScan: bool = False
    batchable: bool = False
    requiresAbility: bool = False


class CreateWorkCenterArgs(_Args):
    name: str = Field(min_length=1)
    description: str
    defaultStandardFactor: Factor
    laborRate: float = Field(ge=0)
    machineRate: float = Field(ge=0)
    overheadRate: float = Field(ge=0)
    locationId: str = Field(min_length=1)
    processes: list[str] | None = None
    alwaysOn: bool = False


Kind = Literal["read", "write", "create"]
"""read: no side effect. write: safe to resend (update by id, delete, activate).
create: may duplicate if resent after an ambiguous failure."""

OPERATIONS: dict[str, tuple[type[_Args], Kind]] = {
    "items/getParts": (GetPartsArgs, "read"),
    "items/createPart": (CreatePartArgs, "create"),
    "items/createRevision": (CreateRevisionArgs, "create"),
    "items/getMakeMethods": (ItemIdArgs, "read"),
    "items/createMethodVersion": (CreateMethodVersionArgs, "create"),
    "items/activateMethodVersion": (IdArgs, "write"),
    "items/getMethodOperationsByMakeMethodId": (MakeMethodIdArgs, "read"),
    "items/createMethodOperation": (MethodOperationArgs, "create"),
    "items/updateMethodOperation": (UpdateMethodOperationArgs, "write"),
    "items/deleteMethodOperation": (IdArgs, "write"),
    "quality/getInspectionDocumentsForItem": (ItemIdArgs, "read"),
    "quality/upsertInspectionDocument": (UpsertInspectionDocumentArgs, "create"),
    "quality/createInspectionDocumentVersion": (CopyFromIdArgs, "create"),
    "quality/saveInspectionDocument": (SaveInspectionDocumentArgs, "create"),
    "quality/getInspectionFeatures": (InspectionDocumentIdArgs, "read"),
    "quality/activateInspectionDocumentVersion": (IdArgs, "write"),
    "quality/getGaugeTypesList": (NoArgs, "read"),
    "resources/getProcessesList": (NoArgs, "read"),
    "resources/getWorkCentersList": (NoArgs, "read"),
    "resources/getLocationsList": (NoArgs, "read"),
    "resources/createProcess": (CreateProcessArgs, "create"),
    "resources/createWorkCenter": (CreateWorkCenterArgs, "create"),
}
"""Every Carbon operation this backend calls: request model and retry class.
``scripts/gen_carbon_ops.py --check`` compares these against a live OpenAPI spec."""

REQUEST_MODELS: dict[str, type[_Args]] = {op: m for op, (m, _) in OPERATIONS.items()}


# ---------------------------------------------------------------- rate limiting


class TokenBucket:
    """Thread-safe token bucket: ``rate`` tokens per ``per`` seconds, at most ``capacity`` banked.

    With capacity C the bucket admits at most ``C + rate`` requests in any
    window of ``per`` seconds, so the default (18/min, capacity 1) stays under
    Carbon's 20/min per key even when idle time has filled the bucket.
    """

    def __init__(self, rate: float = 18.0, per: float = 60.0, capacity: float = 1.0,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        if rate <= 0 or per <= 0 or capacity < 1:
            raise ValueError("rate and per must be > 0 and capacity >= 1")
        self.rate = rate
        self.per = per
        self.capacity = capacity
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._tokens = capacity
        self._last = clock()
        self._blocked_until = 0.0

    def _refill(self, now: float) -> None:
        self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate / self.per)
        self._last = now

    def acquire(self) -> float:
        """Take one token, sleeping as needed. Returns seconds waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                self._refill(now)
                if now >= self._blocked_until and self._tokens >= 1:
                    self._tokens -= 1
                    return waited
                need = max(self._blocked_until - now,
                           (1 - self._tokens) * self.per / self.rate, 0.0)
            wait = max(need, 0.001)
            self._sleep(wait)
            waited += wait

    def pause(self, seconds: float) -> None:
        """Server said slow down: no token until ``seconds`` from now, and drain the bank."""
        with self._lock:
            now = self._clock()
            self._refill(now)
            self._blocked_until = max(self._blocked_until, now + max(seconds, 0.0))
            self._tokens = 0.0
            self._last = max(now, self._last)


# ---------------------------------------------------------------- helpers

_PER_PIECE_TO_MIN: dict[str, float] = {
    "Minutes/Piece": 1.0, "Hours/Piece": 60.0, "Seconds/Piece": 1 / 60,
    "Minutes/100 Pieces": 1 / 100, "Minutes/1000 Pieces": 1 / 1000,
    "Hours/100 Pieces": 60 / 100, "Hours/1000 Pieces": 60 / 1000,
    "Total Minutes": 1.0, "Total Hours": 60.0,
}


def to_minutes(value: Any, unit: str | None, default_unit: str) -> float:
    """Convert a Carbon time + unit (``factor`` enum) to minutes."""
    if value is None:
        return 0.0
    v = float(value)
    unit = unit or default_unit
    if unit in _PER_PIECE_TO_MIN:
        return v * _PER_PIECE_TO_MIN[unit]
    if unit == "Pieces/Hour":
        return 60.0 / v if v else 0.0
    if unit == "Pieces/Minute":
        return 1.0 / v if v else 0.0
    raise ValueError(f"unknown Carbon time unit {unit!r}")


def fmt_num(x: float) -> str:
    """Decimal text for Carbon's text tolerance columns, never exponent form."""
    s = f"{x:.9f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def parse_num(s: Any) -> float | None:
    if s is None or s == "":
        return None
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def sampling_to_carbon(rule: SamplingRule) -> dict[str, Any]:
    """Map our sampling rule onto Carbon's per-feature sampling columns.

    every_n -> Percentage (100/n); first_last -> First with n samples (default
    2: the first and last piece); aql -> AQL at General level II, Normal.
    """
    blank: dict[str, Any] = {
        "samplingPlanType": None, "samplingSampleSize": None, "samplingPercentage": None,
        "samplingAql": None, "samplingInspectionLevel": None, "samplingSeverity": None,
    }
    if rule.kind == "all":
        return {**blank, "samplingPlanType": "All"}
    if rule.kind == "first_last":
        return {**blank, "samplingPlanType": "First", "samplingSampleSize": rule.n or 2}
    if rule.kind == "every_n":
        n = rule.n or 1
        return {**blank, "samplingPlanType": "Percentage",
                "samplingPercentage": round(100.0 / max(n, 1), 6)}
    if rule.kind == "aql":
        if not rule.aql:
            raise CarbonConfigError("sampling rule 'aql' needs an aql value")
        return {**blank, "samplingPlanType": "AQL", "samplingAql": rule.aql,
                "samplingInspectionLevel": "II", "samplingSeverity": "Normal"}
    raise CarbonConfigError(f"unknown sampling rule {rule.kind!r}")


def _norm_rev(r: Any) -> str:
    """Carbon treats '0', '' and NULL as the initial revision."""
    s = "" if r is None else str(r).strip()
    return "" if s in ("", "0") else s


def _rows(data: Any) -> list[dict]:
    """A list answer is either a bare array or ``{results|rows|data: [...], count}``."""
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("results", "rows", "data"):
            if isinstance(data.get(key), list):
                return data[key]
    raise CarbonError(f"expected a list from Carbon, got {type(data).__name__}")


def _key(s: Any) -> str:
    return " ".join(str(s or "").split()).casefold()


def _close(a: float | None, b: float | None, tol: float = 1e-6) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# ---------------------------------------------------------------- backend


class HttpBackend(CarbonBackend):
    """Carbon backend over the official API v1."""

    supports_release_context = True

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        *,
        rate_limit: float = 18.0,
        rate_period_s: float = 60.0,
        burst: float = 1.0,
        timeout_s: float = 30.0,
        max_attempts: int = 8,
        max_rate_limited: int = 200,
        backoff_base_s: float = 0.5,
        backoff_cap_s: float = 30.0,
        call_deadline_s: float = 900.0,
        ambiguity_rounds: int = 8,
        unit_of_measure: str = "EA",
        item_tracking_type: str = "Inventory",
        location_id: str | None = None,
        allow_create_resources: bool = False,
        draft_id_custom_field: str | None = None,
        approval_custom_field: str | None = None,
        mapping: CarbonMapping | None = None,
        bucket: TokenBucket | None = None,
        transport: httpx.BaseTransport | None = None,
        event_hooks: dict[str, list[Callable]] | None = None,
        rng: random.Random | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        api_key = api_key or os.environ.get("CARBON_API_KEY")
        if not api_key:
            raise CarbonConfigError("no Carbon API key: pass api_key or set CARBON_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.bucket = bucket or TokenBucket(rate_limit, rate_period_s, burst)
        self.max_attempts = max_attempts
        self.max_rate_limited = max_rate_limited
        self.backoff_base_s = backoff_base_s
        self.backoff_cap_s = backoff_cap_s
        self.call_deadline_s = call_deadline_s
        self.ambiguity_rounds = ambiguity_rounds
        self.unit_of_measure = unit_of_measure
        self.item_tracking_type = item_tracking_type
        self.mapping = mapping or load_mapping()
        self.location_id = location_id or self.mapping.location_id
        self.allow_create_resources = allow_create_resources or self.mapping.create_missing
        self.draft_id_custom_field = draft_id_custom_field
        self.approval_custom_field = approval_custom_field
        self._draft: Any = None
        self._rng = rng or random.Random()
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout_s,
            transport=transport,
            event_hooks=event_hooks or {},
        )
        # counters (for ReleaseResult.calls and tests)
        self.calls = 0
        self.rate_limited = 0
        self.retries = 0
        self.ambiguous = 0
        self.warnings: list[str] = []
        # release context (set by queue.release_via_queue before each step)
        self._draft_id: str | None = None
        self._wc_kind: dict[str, str] = {}
        self._inspection_plan_id: str | None = None
        self._gauge_types: dict[str, str] | None = None

    # ------------------------------------------------------------ plumbing

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> HttpBackend:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def set_release_context(self, *, draft_id: str | None = None, shop: ShopConfig | None = None,
                            inspection_plan_id: str | None = None, draft: Any = None, **_: Any) -> None:
        """Extra facts the base interface does not carry (used by ``release_via_queue``)."""
        self._draft_id = draft_id
        if shop is not None:
            self._wc_kind = {wc.id: wc.kind for wc in shop.work_centers}
        self._inspection_plan_id = inspection_plan_id
        if draft is not None:
            self._draft = draft
        elif draft_id is not None and getattr(self._draft, "id", None) != draft_id:
            self._draft = None

    def _backoff(self, attempt: int) -> float:
        cap = min(self.backoff_cap_s, self.backoff_base_s * (2 ** (attempt - 1)))
        return self._rng.uniform(cap / 2, cap)

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        raw = resp.headers.get("Retry-After")
        if raw is None:
            return None
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
        try:
            return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (TypeError, ValueError, IndexError, OverflowError):
            return None

    def call(self, op: str, args: _Args | None = None) -> Any:
        """Call one Carbon operation (``module/operation``) with retries; returns the decoded body."""
        if op not in OPERATIONS:
            raise CarbonConfigError(f"operation {op} is not in the known operation table")
        model, kind = OPERATIONS[op]
        if args is None:
            args = model()
        if type(args) is not model:
            raise TypeError(f"{op} takes {model.__name__}, got {type(args).__name__}")
        body = {"args": args.model_dump(mode="json", exclude_unset=True)}
        url = f"/api/v1/{op}"
        started = time.monotonic()
        attempt = 0
        limited = 0
        last = ""
        while True:
            if time.monotonic() - started > self.call_deadline_s:
                raise CarbonRetriesExhausted(op, None, f"deadline exceeded; last: {last}")
            self.bucket.acquire()
            self.calls += 1
            try:
                resp = self._http.post(url, json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
                # never reached the server: safe to resend whatever the kind
                last = f"{type(e).__name__}: {e}"
                attempt += 1
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = f"{type(e).__name__}: {e}"
                if kind == "create":
                    self.ambiguous += 1
                    raise CarbonAmbiguousWrite(op, last) from e
                attempt += 1
            else:
                status = resp.status_code
                if status == 429:
                    limited += 1
                    self.rate_limited += 1
                    if limited > self.max_rate_limited:
                        raise CarbonRetriesExhausted(op, 429, f"rate limited {limited} times")
                    wait = self._retry_after(resp)
                    self.bucket.pause(wait if wait is not None else self._backoff(min(limited, 6)))
                    last = "429 rate limited"
                    continue
                if status >= 500:
                    last = f"HTTP {status}: {resp.text[:200]}"
                    if kind == "create":
                        self.ambiguous += 1
                        raise CarbonAmbiguousWrite(op, last)
                    attempt += 1
                elif status >= 400:
                    raise self._refusal(op, resp)
                else:
                    if not resp.content:
                        return None
                    try:
                        return resp.json()
                    except ValueError as e:
                        raise CarbonApiError(op, status, f"response is not JSON: {resp.text[:200]}") from e
            if attempt >= self.max_attempts:
                raise CarbonRetriesExhausted(op, None, f"{attempt} attempts; last: {last}")
            self.retries += 1
            self._sleep(self._backoff(attempt))

    @staticmethod
    def _refusal(op: str, resp: httpx.Response) -> CarbonApiError:
        body: Any = None
        message = resp.text[:500]
        category = None
        try:
            body = resp.json()
        except ValueError:
            pass
        if isinstance(body, dict):
            message = str(body.get("message") or body.get("error") or message)
            data = body.get("data")
            if isinstance(data, dict):
                category = data.get("category")
                issues = data.get("issues")
                if issues:
                    message += " " + "; ".join(
                        f"{'.'.join(map(str, i.get('path', [])))}: {i.get('message')}"
                        for i in issues if isinstance(i, dict))
        return CarbonApiError(op, resp.status_code, message, category, body)

    def _ensure(self, what: str, lookup: Callable[[], str | None],
                create: Callable[[], str | None]) -> str:
        """Lookup-then-create, repeated while a create's outcome is unknown."""
        last: Exception | None = None
        for _ in range(self.ambiguity_rounds):
            found = lookup()
            if found:
                return found
            try:
                made = create()
            except CarbonAmbiguousWrite as e:
                last = e
                continue
            except CarbonApiError as e:
                if e.status == 409:  # someone (maybe our lost earlier attempt) made it
                    last = e
                    continue
                raise
            if made:
                return made
        raise CarbonError(f"could not confirm {what} after {self.ambiguity_rounds} rounds; last: {last}")

    def _tag(self, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        out: dict[str, Any] = {}
        if self.draft_id_custom_field and self._draft_id:
            out[self.draft_id_custom_field] = self._draft_id
        if self.approval_custom_field and self._draft is not None:
            a = approval_record(self._draft)
            out[self.approval_custom_field] = (f"approved by {a['approved_by']} at {a['approved_at']}; "
                                               f"draft {a['draft_id']}; sha256 {a['content_hash']}")
        if not out:
            return None
        return {**out, **(extra or {})}

    # ------------------------------------------------------------ shop

    def _location(self) -> str:
        """The location new work centers go into: configured, or the company's only one."""
        if self.location_id:
            return self.location_id
        locs = _rows(self.call("resources/getLocationsList"))
        if not locs:
            raise CarbonConfigError("Carbon has no location to put new work centers in")
        if len(locs) > 1:
            raise CarbonConfigError(
                f"Carbon has {len(locs)} locations ({', '.join(str(l.get('name')) for l in locs)}); "
                "set location_id in the Carbon mapping")
        self.location_id = locs[0]["id"]
        return self.location_id

    def _master_diffs(self, what: str, ours: str, row: dict, wants: dict[str, Any]) -> None:
        for field, want in wants.items():
            if field not in row or row[field] is None:
                continue
            have = row[field]
            same = _close(float(have), float(want)) if isinstance(want, float) else have == want
            if not same:
                self.warnings.append(f"{what} {ours} (Carbon {row.get('id')}): {field} is {have!r} in Carbon, "
                                     f"{want!r} in our shop config; Carbon kept")

    def ensure_shop(self, shop: ShopConfig) -> dict[str, str]:
        """Map our processes and work centers onto existing Carbon records.

        The admin's mapping (``mapping.processes`` / ``mapping.work_centers``, our id ->
        Carbon id) comes first; otherwise a record with the same name is used and a
        warning asks for it to be mapped. Carbon's names and rates are never changed;
        differences become warnings. Returns ``{work_center_id: carbon_id,
        "process:<process_id>": carbon_id}``. Missing records are created only with
        ``allow_create_resources=True`` or ``mapping.create_missing`` (creating master
        data needs the customer's approval).
        """
        self._wc_kind = {wc.id: wc.kind for wc in shop.work_centers}
        self.warnings = []
        out: dict[str, str] = {}
        missing: list[str] = []

        def process_rows() -> list[dict]:
            return _rows(self.call("resources/getProcessesList"))

        def wc_rows() -> list[dict]:
            return _rows(self.call("resources/getWorkCentersList"))

        def processes() -> dict[str, str]:
            return {_key(p.get("name")): p["id"] for p in process_rows()}

        def work_centers() -> dict[str, str]:
            return {_key(w.get("name")): w["id"] for w in wc_rows()}

        def resolve(kind: str, ours: str, name: str, rows: list[dict], mapped: dict[str, str]) -> dict | None:
            by_id = {r.get("id"): r for r in rows}
            cid = mapped.get(ours)
            if cid:
                if cid not in by_id:
                    raise CarbonConfigError(f"mapped {kind} {ours} -> {cid} does not exist in Carbon")
                return by_id[cid]
            hits = [r for r in rows if _key(r.get("name")) == _key(name)]
            if len(hits) > 1:
                raise CarbonConfigError(f"{len(hits)} Carbon {kind}s are named {name!r}; map {ours} by id")
            if hits:
                self.warnings.append(f"{kind} {ours} matched Carbon {hits[0].get('id')} by name; "
                                     "add it to the Carbon mapping")
                return hits[0]
            return None

        prows = process_rows()
        seen: set[str] = set()
        for wc in shop.work_centers:
            if wc.process_id in seen:
                continue
            seen.add(wc.process_id)
            prow = resolve("process", wc.process_id, wc.process_name, prows, self.mapping.processes)
            pid = prow["id"] if prow else None
            if prow is not None:
                self._master_diffs("process", wc.process_id, prow, {"name": wc.process_name})
            if pid is None and self.allow_create_resources:
                ptype = {"outside": "Outside Processing", "inspect": "Inspection",
                         "cmm": "Inspection"}.get(wc.kind, "Process")
                args = CreateProcessArgs(name=wc.process_name, processType=ptype,
                                         defaultStandardFactor="Minutes/Piece")
                pid = self._ensure(
                    f"process {wc.process_name!r}",
                    lambda name=wc.process_name: processes().get(_key(name)),
                    lambda a=args: (self.call("resources/createProcess", a) or {}).get("id"))
            if pid is None:
                missing.append(f"process {wc.process_name!r} (ours: {wc.process_id})")
            else:
                out[f"process:{wc.process_id}"] = pid

        wrows = wc_rows()
        for wc in shop.work_centers:
            wrow = resolve("work center", wc.id, wc.name, wrows, self.mapping.work_centers)
            wid = wrow["id"] if wrow else None
            if wrow is not None:
                self._master_diffs("work center", wc.id, wrow, {
                    "name": wc.name, "laborRate": float(wc.labor_rate_per_hr),
                    "machineRate": float(wc.machine_rate_per_hr)})
            pid = out.get(f"process:{wc.process_id}")
            if wid is None and self.allow_create_resources and pid is not None:
                args = CreateWorkCenterArgs(
                    name=wc.name, description=f"{wc.kind} work center",
                    defaultStandardFactor="Minutes/Piece", laborRate=wc.labor_rate_per_hr,
                    machineRate=wc.machine_rate_per_hr, overheadRate=0.0, locationId=self._location(),
                    processes=[pid])
                wid = self._ensure(
                    f"work center {wc.name!r}",
                    lambda name=wc.name: work_centers().get(_key(name)),
                    lambda a=args: (self.call("resources/createWorkCenter", a) or {}).get("id"))
            if wid is None:
                missing.append(f"work center {wc.name!r} (ours: {wc.id})")
            else:
                out[wc.id] = wid
        if missing:
            raise CarbonConfigError(
                "Carbon is missing shop records (create them in Carbon or allow creation): "
                + ", ".join(missing))
        return out

    # ------------------------------------------------------------ part

    def _find_item(self, part_number: str, revision: str) -> tuple[str | None, str | None]:
        """Return (item id of this revision, item id of any revision of the part)."""
        want = _norm_rev(revision)
        any_rev: str | None = None
        offset, page = 0, 100
        while True:
            data = self.call("items/getParts", GetPartsArgs(search=part_number, limit=page, offset=offset))
            rows = _rows(data)
            for row in rows:
                if str(row.get("readableId", row.get("id"))) != part_number:
                    continue
                revs = row.get("revisions") or []
                if not revs and row.get("itemId"):
                    revs = [{"id": row["itemId"], "revision": row.get("revision")}]
                for r in revs:
                    if r.get("id"):
                        any_rev = any_rev or r["id"]
                    if _norm_rev(r.get("revision")) == want and r.get("id"):
                        return r["id"], r["id"]
                any_rev = any_rev or row.get("itemId")
            if len(rows) < page:
                return None, any_rev
            offset += page

    def upsert_part(self, part: PartInput) -> str:
        """Find the item for (part number, revision), creating the part or revision if missing."""
        pn, rev = part.part_number, part.revision

        def lookup() -> str | None:
            return self._find_item(pn, rev)[0]

        def create() -> str | None:
            _, other = self._find_item(pn, rev)
            if other is not None:  # part exists, this revision does not
                res = self.call("items/createRevision",
                                CreateRevisionArgs(type="Part", copyFromId=other, revision=rev))
            else:
                kw: dict[str, Any] = dict(
                    id=pn, revision=rev, name=(part.description or pn)[:255],
                    replenishmentSystem="Make", defaultMethodType="Make to Order",
                    itemTrackingType=self.item_tracking_type, unitOfMeasureCode=self.unit_of_measure)
                if part.description:
                    kw["description"] = part.description
                if part.quantity:
                    kw["lotSize"] = float(part.quantity)
                if (cf := self._tag()) is not None:
                    kw["customFields"] = cf
                res = self.call("items/createPart", CreatePartArgs(**kw))
            return (res or {}).get("id")

        return self._ensure(f"item {pn} rev {rev}", lookup, create)

    # ------------------------------------------------------------ make method

    def _methods(self, item_id: str) -> list[dict]:
        return _rows(self.call("items/getMakeMethods", ItemIdArgs(itemId=item_id)))

    def draft_make_method(self, item_id: str) -> str:
        """Return the item's editable Draft version, creating one (copied from the current) if needed.

        A Draft owned by a change notice (``changeOrderId`` set) is never used.
        """

        def lookup() -> str | None:
            drafts = [m for m in self._methods(item_id)
                      if m.get("status") == "Draft" and not m.get("changeOrderId")]
            if not drafts:
                return None
            return max(drafts, key=lambda m: float(m.get("version") or 0))["id"]

        def create() -> str | None:
            mms = self._methods(item_id)
            if not mms:
                raise CarbonApiError("items/getMakeMethods", None,
                                     f"item {item_id} has no make method to copy a version from")
            active = [m for m in mms if m.get("status") == "Active"]
            source = max(active or mms, key=lambda m: float(m.get("version") or 0))
            version = max(float(m.get("version") or 0) for m in mms) + 1
            self.call("items/createMethodVersion",
                      CreateMethodVersionArgs(copyFromId=source["id"], version=version))
            return None  # the answer's shape is not relied on: look the Draft up again

        return self._ensure(f"Draft make method for item {item_id}", lookup, create)

    def _list_ops(self, make_method_id: str) -> list[dict]:
        return _rows(self.call("items/getMethodOperationsByMakeMethodId",
                               MakeMethodIdArgs(makeMethodId=make_method_id)))

    def _outside_args(self, op: Operation) -> dict[str, Any]:
        """Supplier process, lead time and costs from the mapping. The API cannot send an empty
        number, so a value we do not know is left to Carbon's default and flagged."""
        terms = self.mapping.outside.get(op.work_center_id)
        where = f"op {op.seq} outside processing ({op.work_center_id})"
        out: dict[str, Any] = {}
        if terms is None or not terms.supplier_process_id:
            self.warnings.append(f"{where}: no supplier process mapped; purchasing must set supplier, "
                                 "lead time and cost in Carbon")
            return out
        out["operationSupplierProcessId"] = terms.supplier_process_id
        for field, value, label in (("operationLeadTime", terms.lead_days, "lead time"),
                                    ("operationMinimumCost", terms.minimum_cost, "minimum cost"),
                                    ("operationUnitCost", terms.unit_cost, "unit cost")):
            if value is None:
                self.warnings.append(f"{where}: {label} not in the mapping; Carbon's default stands, check it")
            else:
                out[field] = float(value)
        return out

    def _op_args(self, make_method_id: str, op: Operation, wc_map: dict[str, str]) -> dict[str, Any]:
        wc = wc_map.get(op.work_center_id)
        if wc is None:
            raise CarbonConfigError(f"op {op.seq}: work center {op.work_center_id!r} is not mapped to Carbon")
        proc = wc_map.get(f"process:{op.process_id}") or wc_map.get(op.process_id)
        if proc is None:
            raise CarbonConfigError(f"op {op.seq}: process {op.process_id!r} is not mapped to Carbon")
        kind = self._wc_kind.get(op.work_center_id)
        op_type = "Process"
        insp = None
        if kind == "outside":
            op_type = "Outside Processing"
        elif kind in ("inspect", "cmm") and self._inspection_plan_id:
            op_type, insp = "Inspection", self._inspection_plan_id
        if op.seq < 0:
            raise CarbonConfigError(f"op {op.seq}: negative sequence number")
        args: dict[str, Any] = dict(
            makeMethodId=make_method_id, order=op.seq, operationOrder="After Previous",
            operationType=op_type, processId=proc, workCenterId=wc, description=op.description,
            setupTime=op.setup_min, setupUnit="Total Minutes",
            laborTime=op.run_min_per_part, laborUnit="Minutes/Piece",
            machineTime=op.machine_min_per_part, machineUnit="Minutes/Piece")
        if insp:
            args["inspectionDocumentId"] = insp
        if op_type == "Outside Processing":
            args.update(self._outside_args(op))
        if (cf := self._tag({"mfgrSeq": op.seq})) is not None:
            args["customFields"] = cf
        return args

    @staticmethod
    def normalize_operation(row: dict) -> dict[str, Any]:
        """A Carbon methodOperation row in our units (minutes)."""
        return {
            "seq": int(round(float(row.get("order") or 0))),
            "work_center_id": row.get("workCenterId"),
            "process_id": row.get("processId"),
            "description": row.get("description") or "",
            "operation_type": row.get("operationType"),
            "inspection_document_id": row.get("inspectionDocumentId"),
            "setup_min": to_minutes(row.get("setupTime"), row.get("setupUnit"), "Total Hours"),
            "run_min_per_part": to_minutes(row.get("laborTime"), row.get("laborUnit"), "Hours/Piece"),
            "machine_min_per_part": to_minutes(row.get("machineTime"), row.get("machineUnit"), "Hours/Piece"),
        }

    @staticmethod
    def _op_matches(row: dict, args: dict[str, Any]) -> bool:
        n = HttpBackend.normalize_operation(row)
        return (
            n["seq"] == int(args["order"])
            and n["work_center_id"] == args["workCenterId"]
            and n["process_id"] == args["processId"]
            and n["description"] == args["description"]
            and n["operation_type"] == args["operationType"]
            and (n["inspection_document_id"] or None) == args.get("inspectionDocumentId")
            and (row.get("operationOrder") or "After Previous") == args["operationOrder"]
            and _close(n["setup_min"], args["setupTime"])
            and _close(n["run_min_per_part"], args["laborTime"])
            and _close(n["machine_min_per_part"], args["machineTime"])
            and all(row.get(f) == args[f] if f == "operationSupplierProcessId"
                    else _close(parse_num(row.get(f)), args[f])
                    for f in ("operationSupplierProcessId", "operationLeadTime",
                              "operationMinimumCost", "operationUnitCost") if f in args)
        )

    def replace_operations(self, make_method_id: str, ops: list[Operation],
                           wc_map: dict[str, str]) -> list[str]:
        """Make the Draft method's operations exactly ``ops``, matched by Op No (``order``)."""
        desired = sorted(ops, key=lambda o: o.seq)
        seqs = [o.seq for o in desired]
        if len(set(seqs)) != len(seqs):
            raise CarbonConfigError(f"duplicate operation sequence numbers: {seqs}")
        wanted = {o.seq: self._op_args(make_method_id, o, wc_map) for o in desired}

        existing = self._list_ops(make_method_id)
        by_seq: dict[int, dict] = {}
        extras: list[dict] = []
        for row in sorted(existing, key=lambda r: (float(r.get("order") or 0), str(r.get("id")))):
            s = int(round(float(row.get("order") or 0)))
            if s in wanted and s not in by_seq:
                by_seq[s] = row
            else:
                extras.append(row)

        for row in extras:  # delete first: frees Op Nos, never leaves surplus ops
            self._delete_op(row["id"])

        for seq, args in wanted.items():
            row = by_seq.get(seq)
            if row is not None:
                if not self._op_matches(row, args):
                    self.call("items/updateMethodOperation", UpdateMethodOperationArgs(**args, id=row["id"]))
                continue

            def lookup(seq=seq) -> str | None:
                for r in self._list_ops(make_method_id):
                    if int(round(float(r.get("order") or 0))) == seq:
                        return r["id"]
                return None

            first = [True]

            def lookup_after_first(seq=seq) -> str | None:
                if first[0]:  # we just listed; skip the extra read on the happy path
                    first[0] = False
                    return None
                return lookup(seq)

            self._ensure(f"operation {seq} on make method {make_method_id}", lookup_after_first,
                         lambda a=args: (self.call("items/createMethodOperation",
                                                   MethodOperationArgs(**a)) or {}).get("id"))

        for note in HTTP_NOT_WRITTEN:
            if note not in self.warnings:
                self.warnings.append(note)
        return self._verify_ops(make_method_id, wanted)

    def _delete_op(self, op_id: str) -> None:
        try:
            self.call("items/deleteMethodOperation", IdArgs(id=op_id))
        except CarbonApiError as e:
            if e.status != 404:  # already gone (e.g. our earlier attempt) is fine
                raise

    def _verify_ops(self, make_method_id: str, wanted: dict[int, dict[str, Any]]) -> list[str]:
        """Read back; fix leftovers once (an ambiguous create may have landed twice), then check."""
        for round_ in range(2):
            rows = self._list_ops(make_method_id)
            by_seq: dict[int, list[dict]] = {}
            for r in rows:
                by_seq.setdefault(int(round(float(r.get("order") or 0))), []).append(r)
            problems: list[str] = []
            for s, rs in by_seq.items():
                if s not in wanted:
                    problems.append(f"unexpected op {s}")
                    if round_ == 0:
                        for r in rs:
                            self._delete_op(r["id"])
                elif len(rs) > 1:
                    problems.append(f"op {s} appears {len(rs)} times")
                    if round_ == 0:
                        for r in sorted(rs, key=lambda r: str(r["id"]))[1:]:
                            self._delete_op(r["id"])
            for s, args in wanted.items():
                rs = by_seq.get(s)
                if not rs:
                    problems.append(f"op {s} missing")
                elif not any(self._op_matches(r, args) for r in rs):
                    problems.append(f"op {s} differs")
                    if round_ == 0:
                        self.call("items/updateMethodOperation",
                                  UpdateMethodOperationArgs(**args, id=rs[0]["id"]))
            if not problems:
                return [by_seq[s][0]["id"] for s in sorted(wanted)]
        raise CarbonVerifyError(f"make method {make_method_id} operations do not match: {problems}")

    # ------------------------------------------------------------ inspection plan

    def _plans(self, item_id: str) -> list[dict]:
        docs = _rows(self.call("quality/getInspectionDocumentsForItem", ItemIdArgs(itemId=item_id)))
        ours = [d for d in docs if d.get("name") == PLAN_NAME]
        if not ours:
            return []
        groups: dict[str, list[dict]] = {}
        for d in ours:
            groups.setdefault(d.get("rootInspectionDocumentId") or d["id"], []).append(d)
        root = min(groups)  # one group only; a stray second group is ignored, never extended
        return groups[root]

    def _draft_plan(self, item_id: str) -> str:
        def lookup() -> str | None:
            drafts = [d for d in self._plans(item_id) if d.get("status") == "Draft"]
            if not drafts:
                return None
            return max(drafts, key=lambda d: float(d.get("version") or 0))["id"]

        def create() -> str | None:
            group = self._plans(item_id)
            if not group:
                res = self.call("quality/upsertInspectionDocument",
                                UpsertInspectionDocumentArgs(partId=item_id, name=PLAN_NAME))
                return (res or {}).get("id")
            active = [d for d in group if d.get("status") == "Active"]
            source = max(active or group, key=lambda d: float(d.get("version") or 0))
            self.call("quality/createInspectionDocumentVersion", CopyFromIdArgs(copyFromId=source["id"]))
            return None

        return self._ensure(f"Draft inspection plan for item {item_id}", lookup, create)

    def _gauge_type_id(self, gauge: str) -> str | None:
        if self._gauge_types is None:
            self._gauge_types = {_key(g.get("name")): g["id"]
                                 for g in _rows(self.call("quality/getGaugeTypesList"))}
        gid = self._gauge_types.get(_key(gauge))
        if gid is None and gauge:
            msg = f"gauge type {gauge!r} not found in Carbon; characteristic saved without a gauge type"
            if msg not in self.warnings:
                self.warnings.append(msg)
        return gid

    def _feature_fields(self, c: Characteristic) -> dict[str, Any]:
        return {
            "label": c.id, "pageNumber": 1, "description": c.description,
            "nominalValue": fmt_num(c.nominal), "tolerancePlus": fmt_num(c.plus),
            "toleranceMinus": fmt_num(c.minus), "unit": c.unit, "type": "Measurement",
            "gaugeTypeId": self._gauge_type_id(c.gauge),
            **sampling_to_carbon(c.sampling),
        }

    @staticmethod
    def feature_client_id(plan_id: str, char_id: str) -> str:
        return "mfgr_" + hashlib.sha256(f"{plan_id}:{char_id}".encode()).hexdigest()[:24]

    @staticmethod
    def _feature_matches(row: dict, f: dict[str, Any]) -> bool:
        for k, v in f.items():
            got = row.get(k)
            if k in ("nominalValue", "tolerancePlus", "toleranceMinus"):
                if not _close(parse_num(got), parse_num(v)):
                    return False
            elif k in ("samplingPercentage", "samplingAql"):
                if not _close(None if got is None else float(got), v):
                    return False
            elif k == "pageNumber":
                if int(got or 0) != v:
                    return False
            elif (got if got != "" else None) != v:
                return False
        return True

    def replace_inspection_plan(self, item_id: str, chars: list[Characteristic]) -> str:
        """Make our Draft inspection plan's characteristics exactly ``chars`` (matched by label)."""
        ids = [c.id for c in chars]
        if len(set(ids)) != len(ids):
            raise CarbonConfigError(f"duplicate characteristic ids: {ids}")
        plan_id = self._draft_plan(item_id)
        wanted = {c.id: self._feature_fields(c) for c in chars}
        last: Exception | None = None
        for _ in range(self.ambiguity_rounds):
            rows = _rows(self.call("quality/getInspectionFeatures",
                                   InspectionDocumentIdArgs(inspectionDocumentId=plan_id)))
            seen: set[str] = set()
            create: list[FeatureCreate] = []
            update: list[FeatureUpdate] = []
            delete: list[str] = []
            for r in sorted(rows, key=lambda r: str(r.get("id"))):
                label = r.get("label")
                if label not in wanted or label in seen:
                    delete.append(r["id"])
                    continue
                seen.add(label)
                if not self._feature_matches(r, wanted[label]):
                    update.append(FeatureUpdate(id=r["id"], **wanted[label]))
            for cid, f in wanted.items():
                if cid not in seen:
                    create.append(FeatureCreate(id=self.feature_client_id(plan_id, cid), **f))
            if not (create or update or delete):
                return plan_id
            try:
                self.call("quality/saveInspectionDocument", SaveInspectionDocumentArgs(
                    inspectionDocumentId=plan_id,
                    features=FeaturesPayload(create=create, update=update, delete=delete)))
            except CarbonAmbiguousWrite as e:
                last = e
            except CarbonApiError as e:
                if e.status != 409:  # a taken client id: our earlier save landed; re-diff
                    raise
                last = e
        raise CarbonVerifyError(f"inspection plan {plan_id} did not converge; last: {last}")

    # ------------------------------------------------------------ activation + read back

    def activate(self, make_method_id: str, inspection_plan_id: str) -> None:
        """Publish the plan, then activate the make method (the very last write)."""
        if inspection_plan_id:
            self.call("quality/activateInspectionDocumentVersion", IdArgs(id=inspection_plan_id))
        self.call("items/activateMethodVersion", IdArgs(id=make_method_id))

    @staticmethod
    def normalize_feature(row: dict) -> dict[str, Any]:
        return {
            "id": row.get("label"),
            "description": row.get("description") or "",
            "nominal": parse_num(row.get("nominalValue")),
            "plus": parse_num(row.get("tolerancePlus")),
            "minus": parse_num(row.get("toleranceMinus")),
            "unit": row.get("unit"),
            "gauge_type_id": row.get("gaugeTypeId"),
            "sampling": {k: row.get(k) for k in (
                "samplingPlanType", "samplingSampleSize", "samplingPercentage", "samplingAql",
                "samplingInspectionLevel", "samplingSeverity")},
        }

    def read_back(self, item_id: str) -> dict:
        """The item's Active make method and our Active plan, normalized (minutes, floats)."""
        out: dict[str, Any] = {"item_id": item_id, "make_method_id": None, "make_method_version": None,
                               "operations": [], "operation_ids": [], "inspection_plan_id": None,
                               "characteristics": []}
        active = [m for m in self._methods(item_id) if m.get("status") == "Active"]
        if active:
            mm = max(active, key=lambda m: float(m.get("version") or 0))
            out["make_method_id"], out["make_method_version"] = mm["id"], mm.get("version")
            rows = sorted(self._list_ops(mm["id"]), key=lambda r: float(r.get("order") or 0))
            out["operations"] = [self.normalize_operation(r) for r in rows]
            out["operation_ids"] = [r["id"] for r in rows]
        plans = [d for d in self._plans(item_id) if d.get("status") == "Active"]
        if plans:
            plan = max(plans, key=lambda d: float(d.get("version") or 0))
            out["inspection_plan_id"] = plan["id"]
            rows = _rows(self.call("quality/getInspectionFeatures",
                                   InspectionDocumentIdArgs(inspectionDocumentId=plan["id"])))
            out["characteristics"] = sorted((self.normalize_feature(r) for r in rows),
                                            key=lambda c: str(c["id"]))
        return out
