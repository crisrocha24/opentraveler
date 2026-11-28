"""Direct-Postgres Carbon backend. TEST PATH ONLY, for our own self-hosted Carbon.

Writes the same records an engineer would make in Carbon's UI, straight into
Carbon's Postgres, following Carbon's own invariants:

- every row carries ``companyId`` and the audit ``createdBy``/``updatedBy``;
- ids come from the table defaults (``xid()`` / ``id('idc')``), never from us;
- the part is an ``item`` row (one per revision, ``readableId`` = part number)
  plus a ``part`` row keyed by the readable id;
- operations are only ever written into a **Draft** ``makeMethod`` version; an
  Active version is never edited. Activation archives the previously Active
  version of the item under a lock on all its versions;
- the inspection plan is a versioned ``inspectionDocument``: only a Draft is
  edited, publishing archives the Active version of the same version group
  and repoints method operations to the new one.

Idempotency: our own ids are stored under ``customFields.mfgr.id`` (process,
work center) and the inspection plan is found by its name inside the item's
plan version group. Every replace is a diff (update / insert / delete by key),
so writing the same input twice leaves the same rows with the same ids.

Values written (sampling columns, tolerance text) and the ``read_back`` shape
are the same as :class:`~mfgr.carbon.http_backend.HttpBackend`, so the two are
interchangeable under ``mfgr.carbon.release`` and ``mfgr.carbon.queue``.

Only routing operations and the inspection plan are managed. Bill-of-material
lines (``methodMaterial``) are not written; a new method version starts with
none.

Driver: pg8000 (BSD). Connection: a ``postgresql://user:pass@host:port/db`` URL
with rights on Carbon's ``public`` schema (on the test instance the ``postgres``
role, which bypasses RLS).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pg8000.native

from mfgr.carbon.base import CarbonBackend
from mfgr.carbon.http_backend import fmt_num, parse_num, sampling_to_carbon, to_minutes
from mfgr.model import Characteristic, Operation, PartInput, ShopConfig, WorkCenter

# Our work-center kind -> Carbon operationType.
KIND_TO_OPERATION_TYPE: dict[str, str] = {
    "outside": "Outside Processing",
    "inspect": "Inspection",
    "cmm": "Inspection",
}

PROCESS_KEY_PREFIX = "process:"  # ensure_shop map: "process:<our process id>" -> Carbon process id

SETUP_UNIT = "Total Minutes"
RUN_UNIT = "Minutes/Piece"

MFGR_KEY = "mfgr"  # key inside customFields

SAMPLING_COLS = ("samplingPlanType", "samplingSampleSize", "samplingPercentage", "samplingAql",
                 "samplingInspectionLevel", "samplingSeverity")


class CarbonReleaseError(RuntimeError):
    """A release input that Carbon's own rules would refuse, or a broken invariant."""


def operation_type_for(kind: str) -> str:
    return KIND_TO_OPERATION_TYPE.get(kind, "Process")


def plan_name(readable_id: str, revision: str) -> str:
    return f"{readable_id} rev {revision} inspection plan"


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    return v


def connect(dsn: str, timeout: int = 10) -> pg8000.native.Connection:
    """Open a pg8000 connection from a ``postgresql://`` URL."""
    u = urlparse(dsn)
    if u.scheme not in ("postgresql", "postgres"):
        raise CarbonReleaseError("CARBON_DSN must be a postgresql:// URL")
    q = parse_qs(u.query)
    ssl = None if q.get("sslmode", ["disable"])[0] in ("disable", "allow", "prefer") else True
    return pg8000.native.Connection(
        user=unquote(u.username or "postgres"),
        password=unquote(u.password) if u.password else None,
        host=u.hostname or "127.0.0.1",
        port=u.port or 5432,
        database=(u.path or "/postgres").lstrip("/") or "postgres",
        timeout=timeout,
        ssl_context=ssl,
    )


_PLACEHOLDER = re.compile(r"%(s|%)")


def _native_sql(sql: str, n: int) -> str:
    """``%s`` placeholders -> pg8000 native ``:pN``; ``%%`` -> ``%``."""
    i = -1

    def sub(m: re.Match) -> str:
        nonlocal i
        if m.group(1) == "%":
            return "%"
        i += 1
        return f":p{i}"

    out = _PLACEHOLDER.sub(sub, sql)
    if i + 1 != n:
        raise CarbonReleaseError(f"SQL has {i + 1} placeholders, {n} values given")
    return out


class DbBackend(CarbonBackend):
    def __init__(
        self,
        dsn: str,
        company_id: str | None = None,
        user_id: str | None = None,
        location_id: str | None = None,
        connect_timeout: int = 10,
    ) -> None:
        self.conn = connect(dsn, connect_timeout)
        self._depth = 0
        self.company_id = company_id or self._only_company()
        self.user_id = user_id or self._company_user()
        self._location_id = location_id
        self._shop_kinds: dict[str, str] = {}  # our work center id -> kind
        self.calls = 0  # backend method calls, for ReleaseResult.calls

    # ---------- plumbing ----------

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "DbBackend":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def tx(self) -> Iterator[None]:
        """One real transaction; nested uses join the outer one."""
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self.conn.run("BEGIN")
        self._depth = 1
        try:
            yield
        except BaseException:
            self._depth = 0
            self.conn.run("ROLLBACK")
            raise
        self._depth = 0
        self.conn.run("COMMIT")

    def _q(self, sql: str, params: tuple = ()) -> list[dict]:
        rows = self.conn.run(_native_sql(sql, len(params)), **{f"p{i}": v for i, v in enumerate(params)})
        cols = [c["name"] for c in (self.conn.columns or [])]
        return [dict(zip(cols, r)) for r in (rows or [])]

    def _one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self._q(sql, params)
        return rows[0] if rows else None

    def _only_company(self) -> str:
        rows = self._q('SELECT "id" FROM "company" ORDER BY "createdAt" LIMIT 2')
        if len(rows) != 1:
            raise CarbonReleaseError(
                f"expected exactly one company on the test instance, found {len(rows)}; pass company_id"
            )
        return rows[0]["id"]

    def _company_user(self) -> str:
        row = self._one(
            'SELECT "userId" FROM "userToCompany" WHERE "companyId" = %s AND "role" = \'employee\' '
            'ORDER BY "userId" LIMIT 1',
            (self.company_id,),
        )
        if not row:
            raise CarbonReleaseError("no employee user in the company; pass user_id")
        return row["userId"]

    def _lock(self, key: str) -> None:
        self._q("SELECT 1 AS locked FROM pg_advisory_xact_lock(hashtext(%s::text))",
                (f"mfgr:{self.company_id}:{key}",))

    def set_release_context(self, *, shop: ShopConfig | None = None, **_: Any) -> None:
        """Same hook as HttpBackend: learn work-center kinds without re-running ensure_shop."""
        if shop is not None:
            self._shop_kinds.update({wc.id: wc.kind for wc in shop.work_centers})

    def _location(self) -> str:
        if self._location_id:
            return self._location_id
        row = self._one(
            'SELECT "id" FROM "location" WHERE "companyId" = %s ORDER BY "name", "id" LIMIT 1',
            (self.company_id,),
        )
        if row is None:
            row = self._one(
                'INSERT INTO "location" ("name", "addressLine1", "city", "postalCode", "timezone", '
                '"companyId", "createdBy") VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING "id"',
                ("Test Shop", "n/a", "n/a", "00000", "UTC", self.company_id, self.user_id),
            )
        self._location_id = row["id"]
        return self._location_id

    # ---------- shop ----------

    def ensure_shop(self, shop: ShopConfig) -> dict[str, str]:
        self.calls += 1
        out: dict[str, str] = {}
        with self.tx():
            self._lock("shop")
            location_id = self._location()
            processes: dict[str, WorkCenter] = {}
            for wc in shop.work_centers:
                processes.setdefault(wc.process_id, wc)
                self._shop_kinds[wc.id] = wc.kind
            for pid, wc in processes.items():
                out[PROCESS_KEY_PREFIX + pid] = self._ensure_process(pid, wc)
            for wc in shop.work_centers:
                if wc.id in out:
                    raise CarbonReleaseError(f"duplicate work center id {wc.id!r}")
                wc_id = self._ensure_work_center(wc, location_id)
                out[wc.id] = wc_id
                proc = out[PROCESS_KEY_PREFIX + wc.process_id]
                self._q(
                    'INSERT INTO "workCenterProcess" ("workCenterId", "processId", "companyId", "createdBy") '
                    'SELECT %s::text, %s::text, %s::text, %s::text WHERE NOT EXISTS (SELECT 1 FROM "workCenterProcess" '
                    'WHERE "workCenterId" = %s AND "processId" = %s AND "companyId" = %s)',
                    (wc_id, proc, self.company_id, self.user_id, wc_id, proc, self.company_id),
                )
        return out

    def _ensure_process(self, pid: str, wc: WorkCenter) -> str:
        ptype = operation_type_for(wc.kind)
        row = self._one(
            'SELECT "id", "name", "processType" FROM "process" WHERE "companyId" = %s '
            "AND \"customFields\"->'mfgr'->>'id' = %s",
            (self.company_id, pid),
        )
        if row:
            if row["name"] != wc.process_name or row["processType"] != ptype:
                self._q(
                    'UPDATE "process" SET "name" = %s, "processType" = %s, "updatedBy" = %s, "updatedAt" = now() '
                    'WHERE "id" = %s AND "companyId" = %s',
                    (wc.process_name, ptype, self.user_id, row["id"], self.company_id),
                )
            return row["id"]
        row = self._one(
            'INSERT INTO "process" ("name", "processType", "defaultStandardFactor", "customFields", '
            '"companyId", "createdBy") VALUES (%s, %s, %s, %s::jsonb, %s, %s) RETURNING "id"',
            (wc.process_name, ptype, RUN_UNIT, json.dumps({MFGR_KEY: {"id": pid}}), self.company_id, self.user_id),
        )
        return row["id"]

    def _ensure_work_center(self, wc: WorkCenter, location_id: str) -> str:
        want = (wc.name, Decimal(str(wc.labor_rate_per_hr)), Decimal(str(wc.machine_rate_per_hr)))
        fields = json.dumps({MFGR_KEY: {"id": wc.id, "kind": wc.kind}})
        row = self._one(
            'SELECT "id", "name", "laborRate", "machineRate", "customFields" FROM "workCenter" '
            "WHERE \"companyId\" = %s AND \"customFields\"->'mfgr'->>'id' = %s",
            (self.company_id, wc.id),
        )
        if row:
            have = (row["name"], Decimal(str(row["laborRate"])), Decimal(str(row["machineRate"])))
            kind = ((row["customFields"] or {}).get(MFGR_KEY) or {}).get("kind")
            if have != want or kind != wc.kind:
                self._q(
                    'UPDATE "workCenter" SET "name" = %s, "laborRate" = %s, "machineRate" = %s, '
                    '"customFields" = %s::jsonb, "updatedBy" = %s, "updatedAt" = now() '
                    'WHERE "id" = %s AND "companyId" = %s',
                    (*want, fields, self.user_id, row["id"], self.company_id),
                )
            return row["id"]
        row = self._one(
            'INSERT INTO "workCenter" ("name", "description", "locationId", "laborRate", "machineRate", '
            '"overheadRate", "defaultStandardFactor", "customFields", "companyId", "createdBy") '
            'VALUES (%s, %s, %s, %s, %s, 0, %s, %s::jsonb, %s, %s) RETURNING "id"',
            (wc.name, wc.kind, location_id, want[1], want[2], RUN_UNIT, fields, self.company_id, self.user_id),
        )
        return row["id"]

    # ---------- part ----------

    def upsert_part(self, part: PartInput) -> str:
        self.calls += 1
        name = (part.description or part.part_number).strip()
        with self.tx():
            self._lock(f"item:{part.part_number}")
            row = self._one(
                'SELECT "id", "name", "description" FROM "item" WHERE "readableId" = %s AND "revision" = %s '
                'AND "companyId" = %s AND "type" = \'Part\'',
                (part.part_number, part.revision, self.company_id),
            )
            if row:
                if row["name"] != name or (row["description"] or "") != (part.description or ""):
                    self._q(
                        'UPDATE "item" SET "name" = %s, "description" = %s, "updatedBy" = %s, "updatedAt" = now() '
                        'WHERE "id" = %s AND "companyId" = %s',
                        (name, part.description or None, self.user_id, row["id"], self.company_id),
                    )
                item_id = row["id"]
            else:
                uom = self._one(
                    'SELECT "code" FROM "unitOfMeasure" WHERE "companyId" = %s AND "code" = \'EA\'',
                    (self.company_id,),
                )
                row = self._one(
                    'INSERT INTO "item" ("readableId", "revision", "name", "description", "type", '
                    '"replenishmentSystem", "defaultMethodType", "itemTrackingType", "unitOfMeasureCode", '
                    '"active", "companyId", "createdBy") VALUES (%s, %s, %s, %s, \'Part\', \'Make\', '
                    "'Make to Order', 'Inventory', %s, true, %s, %s) RETURNING \"id\"",
                    (part.part_number, part.revision, name, part.description or None,
                     uom["code"] if uom else None, self.company_id, self.user_id),
                )
                item_id = row["id"]
            self._q(
                'INSERT INTO "part" ("id", "companyId", "createdBy") SELECT %s::text, %s::text, %s::text '
                'WHERE NOT EXISTS (SELECT 1 FROM "part" WHERE "id" = %s AND "companyId" = %s)',
                (part.part_number, self.company_id, self.user_id, part.part_number, self.company_id),
            )
        return item_id

    def _item(self, item_id: str) -> dict:
        row = self._one(
            'SELECT "id", "readableId", "revision", "name", "description" FROM "item" '
            'WHERE "id" = %s AND "companyId" = %s',
            (item_id, self.company_id),
        )
        if not row:
            raise CarbonReleaseError(f"item {item_id} not found in company")
        return row

    def _lock_item_methods(self, item_id: str) -> list[dict]:
        """Lock every make-method version of the item, in id order."""
        return self._q(
            'SELECT "id", "version", "status", "changeOrderId" FROM "makeMethod" '
            'WHERE "itemId" = %s AND "companyId" = %s ORDER BY "id" FOR UPDATE',
            (item_id, self.company_id),
        )

    # ---------- make method ----------

    def draft_make_method(self, item_id: str) -> str:
        self.calls += 1
        with self.tx():
            self._item(item_id)
            versions = self._lock_item_methods(item_id)
            drafts = [v for v in versions if v["status"] == "Draft" and v["changeOrderId"] is None]
            if drafts:
                return max(drafts, key=lambda v: v["version"])["id"]
            next_version = max((Decimal(str(v["version"])) for v in versions), default=Decimal(0)) + 1
            row = self._one(
                'INSERT INTO "makeMethod" ("itemId", "version", "status", "companyId", "createdBy") '
                'VALUES (%s, %s, \'Draft\', %s, %s) RETURNING "id"',
                (item_id, next_version, self.company_id, self.user_id),
            )
            return row["id"]

    def _method(self, make_method_id: str, lock: bool = False) -> dict:
        row = self._one(
            'SELECT "id", "itemId", "version", "status" FROM "makeMethod" WHERE "id" = %s AND "companyId" = %s'
            + (" FOR UPDATE" if lock else ""),
            (make_method_id, self.company_id),
        )
        if not row:
            raise CarbonReleaseError(f"make method {make_method_id} not found")
        return row

    def _kind_of(self, carbon_wc_id: str) -> str:
        """Work-center kind recorded by ensure_shop, for a backend that did not run it itself."""
        row = self._one(
            "SELECT \"customFields\"->'mfgr'->>'kind' AS kind FROM \"workCenter\" "
            'WHERE "id" = %s AND "companyId" = %s',
            (carbon_wc_id, self.company_id),
        )
        return (row or {}).get("kind") or ""

    OP_COLS = ("operationType", "processId", "workCenterId", "description", "setupTime", "setupUnit",
               "laborTime", "laborUnit", "machineTime", "machineUnit", "customFields")

    def replace_operations(self, make_method_id: str, ops: list[Operation], wc_map: dict[str, str]) -> list[str]:
        self.calls += 1
        seqs = [o.seq for o in ops]
        if len(set(seqs)) != len(seqs):
            raise CarbonReleaseError("operation seq numbers must be unique")
        wanted: list[dict] = []
        for op in sorted(ops, key=lambda o: o.seq):
            if op.seq <= 0:
                raise CarbonReleaseError(f"op {op.seq}: seq must be positive")
            if not op.description.strip():
                raise CarbonReleaseError(f"op {op.seq}: description is required")
            if op.work_center_id not in wc_map:
                raise CarbonReleaseError(f"op {op.seq}: work center {op.work_center_id!r} not in the shop")
            pkey = PROCESS_KEY_PREFIX + op.process_id
            if pkey not in wc_map:
                raise CarbonReleaseError(f"op {op.seq}: process {op.process_id!r} not in the shop")
            for label, v in (("setup", op.setup_min), ("run", op.run_min_per_part), ("machine", op.machine_min_per_part)):
                if v is None or v < 0:
                    raise CarbonReleaseError(f"op {op.seq}: {label} time must be >= 0")
            kind = self._shop_kinds.get(op.work_center_id) or self._kind_of(wc_map[op.work_center_id])
            wanted.append({
                "order": float(op.seq),
                "operationType": operation_type_for(kind),
                "processId": wc_map[pkey],
                "workCenterId": wc_map[op.work_center_id],
                "description": op.description,
                "setupTime": Decimal(str(op.setup_min)), "setupUnit": SETUP_UNIT,
                "laborTime": Decimal(str(op.run_min_per_part)), "laborUnit": RUN_UNIT,
                "machineTime": Decimal(str(op.machine_min_per_part)), "machineUnit": RUN_UNIT,
                "customFields": {MFGR_KEY: {
                    "seq": op.seq,
                    "workCenterId": op.work_center_id,
                    "processId": op.process_id,
                    "featureIds": list(op.feature_ids),
                    "inspectionCharacteristicIds": list(op.inspection_characteristic_ids),
                }},
            })

        cols = self.OP_COLS

        def vals(w: dict) -> list:
            return [json.dumps(w[c]) if c == "customFields" else w[c] for c in cols]

        def same(cur: dict, w: dict) -> bool:
            for c in cols:
                a, b = cur[c], w[c]
                if isinstance(b, Decimal):
                    if a is None or Decimal(str(a)) != b:
                        return False
                elif a != b:
                    return False
            return True

        with self.tx():
            mm = self._method(make_method_id, lock=True)
            if mm["status"] != "Draft":
                raise CarbonReleaseError(f"make method {make_method_id} is {mm['status']}; only a Draft is editable")
            existing = self._q(
                'SELECT "id", "order", ' + ", ".join(f'"{c}"' for c in cols) + ' FROM "methodOperation" '
                'WHERE "makeMethodId" = %s AND "companyId" = %s ORDER BY "order", "id"',
                (make_method_id, self.company_id),
            )
            by_order: dict[float, dict] = {}
            extra: list[str] = []
            for r in existing:
                if float(r["order"]) in by_order:
                    extra.append(r["id"])
                else:
                    by_order[float(r["order"])] = r
            wanted_orders = {w["order"] for w in wanted}
            extra += [r["id"] for o, r in by_order.items() if o not in wanted_orders]
            for op_id in extra:
                self._q(
                    'DELETE FROM "methodOperation" WHERE "id" = %s AND "companyId" = %s AND "makeMethodId" = %s',
                    (op_id, self.company_id, make_method_id),
                )
            ids: list[str] = []
            for w in wanted:
                cur = by_order.get(w["order"])
                if cur is not None:
                    if not same(cur, w):
                        self._q(
                            'UPDATE "methodOperation" SET '
                            + ", ".join(f'"{c}" = %s' + ("::jsonb" if c == "customFields" else "") for c in cols)
                            + ', "updatedBy" = %s, "updatedAt" = now() WHERE "id" = %s AND "companyId" = %s',
                            (*vals(w), self.user_id, cur["id"], self.company_id),
                        )
                    ids.append(cur["id"])
                else:
                    row = self._one(
                        'INSERT INTO "methodOperation" ("makeMethodId", "order", "operationOrder", '
                        + ", ".join(f'"{c}"' for c in cols)
                        + ', "companyId", "createdBy") VALUES (%s, %s, \'After Previous\', '
                        + ", ".join("%s::jsonb" if c == "customFields" else "%s" for c in cols)
                        + ", %s, %s) RETURNING \"id\"",
                        (make_method_id, w["order"], *vals(w), self.company_id, self.user_id),
                    )
                    ids.append(row["id"])
        return ids

    # ---------- inspection plan ----------

    def _plan_group(self, item: dict, lock: bool = True) -> list[dict]:
        name = plan_name(item["readableId"], item["revision"] or "0")
        roots = self._q(
            'SELECT "id" FROM "inspectionDocument" WHERE "partId" = %s AND "companyId" = %s AND "name" = %s '
            'AND "rootInspectionDocumentId" IS NULL ORDER BY "createdAt", "id"',
            (item["id"], self.company_id, name),
        )
        if not roots:
            return []
        root = roots[0]["id"]
        return self._q(
            'SELECT "id", "version", "status" FROM "inspectionDocument" WHERE "companyId" = %s '
            'AND ("id" = %s OR "rootInspectionDocumentId" = %s) ORDER BY "id"' + (" FOR UPDATE" if lock else ""),
            (self.company_id, root, root),
        )

    def _gauge_type(self, name: str) -> str:
        row = self._one(
            'SELECT "id" FROM "gaugeType" WHERE lower("name") = lower(%s) '
            'AND ("companyId" = %s OR "companyId" IS NULL) ORDER BY "companyId" NULLS LAST, "id" LIMIT 1',
            (name, self.company_id),
        )
        if row:
            return row["id"]
        return self._one(
            'INSERT INTO "gaugeType" ("name", "companyId", "createdBy") VALUES (%s, %s, %s) RETURNING "id"',
            (name, self.company_id, self.user_id),
        )["id"]

    def _feature_rows(self, plan_id: str) -> list[dict]:
        return self._q(
            'SELECT f."id", f."label", f."description", f."nominalValue", f."tolerancePlus", f."toleranceMinus", '
            'f."unit", f."type", f."samplingPlanType", f."samplingSampleSize", f."samplingPercentage", '
            'f."samplingAql", f."samplingInspectionLevel", f."samplingSeverity", f."gaugeTypeId", g."name" AS "gauge" '
            'FROM "inspectionFeature" f LEFT JOIN "gaugeType" g ON g."id" = f."gaugeTypeId" '
            'WHERE f."inspectionDocumentId" = %s AND f."companyId" = %s ORDER BY f."createdAt", f."label", f."id"',
            (plan_id, self.company_id),
        )

    FEATURE_COLS = ("description", "nominalValue", "tolerancePlus", "toleranceMinus", "unit", "type",
                    "gaugeTypeId", *SAMPLING_COLS)

    def _wanted_features(self, chars: list[Characteristic]) -> list[dict]:
        ids = [c.id for c in chars]
        if len(set(ids)) != len(ids):
            raise CarbonReleaseError("characteristic ids must be unique")
        out = []
        for c in chars:
            if c.plus < 0 or c.minus < 0:
                raise CarbonReleaseError(f"{c.id}: tolerances are magnitudes and must be >= 0")
            s = sampling_to_carbon(c.sampling)
            out.append({
                "label": c.id,
                "description": c.description,
                "nominalValue": fmt_num(c.nominal),
                "tolerancePlus": fmt_num(c.plus),
                "toleranceMinus": fmt_num(c.minus),
                "unit": c.unit,
                "type": "Measurement",
                "gaugeTypeId": self._gauge_type(c.gauge),
                **{k: (Decimal(str(v)) if isinstance(v, float) else v) for k, v in s.items()},
            })
        return out

    @classmethod
    def _same_feature(cls, have: dict, want: dict) -> bool:
        for c in cls.FEATURE_COLS:
            a, b = have.get(c), want.get(c)
            if isinstance(a, (Decimal, float)) or isinstance(b, (Decimal, float)):
                if (a is None) != (b is None):
                    return False
                if a is not None and abs(Decimal(str(a)) - Decimal(str(b))) > Decimal("1e-6"):
                    return False
            elif a != b:
                return False
        return True

    def replace_inspection_plan(self, item_id: str, chars: list[Characteristic]) -> str:
        self.calls += 1
        with self.tx():
            item = self._item(item_id)
            self._lock(f"plan:{item_id}")
            wanted = self._wanted_features(chars)
            group = self._plan_group(item)
            drafts = [v for v in group if v["status"] == "Draft"]
            active = [v for v in group if v["status"] == "Active"]
            if not drafts and active:
                have = self._feature_rows(active[0]["id"])
                if [h["label"] for h in have] == [w["label"] for w in wanted] and all(
                    self._same_feature(h, w) for h, w in zip(have, wanted)
                ):
                    return active[0]["id"]  # already published exactly as asked
            name = plan_name(item["readableId"], item["revision"] or "0")
            if drafts:
                plan_id = max(drafts, key=lambda v: v["version"])["id"]
            elif group:
                root_id = self._root_of(group)
                plan_id = self._one(
                    'INSERT INTO "inspectionDocument" ("name", "partId", "version", "status", '
                    '"rootInspectionDocumentId", "companyId", "createdBy") '
                    'VALUES (%s, %s, %s, \'Draft\', %s, %s, %s) RETURNING "id"',
                    (name, item_id, max(Decimal(str(v["version"])) for v in group) + 1, root_id,
                     self.company_id, self.user_id),
                )["id"]
            else:
                plan_id = self._one(
                    'INSERT INTO "inspectionDocument" ("name", "partId", "version", "status", "companyId", "createdBy") '
                    'VALUES (%s, %s, 1, \'Draft\', %s, %s) RETURNING "id"',
                    (name, item_id, self.company_id, self.user_id),
                )["id"]

            have = {h["label"]: h for h in self._feature_rows(plan_id)}
            wanted_labels = [w["label"] for w in wanted]
            gone = [h["id"] for lbl, h in have.items() if lbl not in wanted_labels]
            # Order is part of the plan: if surviving rows are out of order, rebuild them.
            surviving = [lbl for lbl in have if lbl in wanted_labels]
            if surviving != [lbl for lbl in wanted_labels if lbl in have]:
                gone += [have[lbl]["id"] for lbl in surviving]
                for lbl in surviving:
                    del have[lbl]
            for fid in gone:
                self._q(
                    'DELETE FROM "inspectionFeature" WHERE "id" = %s AND "companyId" = %s '
                    'AND "inspectionDocumentId" = %s',
                    (fid, self.company_id, plan_id),
                )
            cols = self.FEATURE_COLS
            for i, w in enumerate(wanted):
                cur = have.get(w["label"])
                if cur is not None:
                    if not self._same_feature(cur, w):
                        self._q(
                            'UPDATE "inspectionFeature" SET ' + ", ".join(f'"{c}" = %s' for c in cols)
                            + ', "updatedBy" = %s, "updatedAt" = now() WHERE "id" = %s AND "companyId" = %s',
                            (*[w[c] for c in cols], self.user_id, cur["id"], self.company_id),
                        )
                else:
                    # createdAt a microsecond apart keeps the plan's order (Carbon lists by createdAt).
                    self._q(
                        'INSERT INTO "inspectionFeature" ("inspectionDocumentId", "label", "pageNumber", '
                        + ", ".join(f'"{c}"' for c in cols)
                        + ', "companyId", "createdBy", "createdAt") VALUES (%s, %s, 1, '
                        + ", ".join(["%s"] * len(cols))
                        + ", %s, %s, clock_timestamp() + make_interval(secs => %s::float8))",
                        (plan_id, w["label"], *[w[c] for c in cols], self.company_id, self.user_id, i * 1e-6),
                    )
        return plan_id

    def _root_of(self, group: list[dict]) -> str:
        ids = [g["id"] for g in group]
        row = self._one(
            'SELECT "id" FROM "inspectionDocument" WHERE "id" = ANY(%s::text[]) AND "companyId" = %s '
            'AND "rootInspectionDocumentId" IS NULL LIMIT 1',
            (ids, self.company_id),
        )
        if not row:
            raise CarbonReleaseError("inspection plan group has no root version")
        return row["id"]

    # ---------- activate ----------

    def activate(self, make_method_id: str, inspection_plan_id: str) -> None:
        self.calls += 1
        with self.tx():
            mm = self._method(make_method_id)
            versions = self._lock_item_methods(mm["itemId"])
            status = {v["id"]: v["status"] for v in versions}.get(make_method_id)
            if status == "Archived":
                raise CarbonReleaseError("refusing to re-activate an Archived make method")

            if inspection_plan_id:
                self._activate_plan(inspection_plan_id, mm["itemId"])
                self._q(
                    'UPDATE "methodOperation" SET "inspectionDocumentId" = %s, "updatedBy" = %s, "updatedAt" = now() '
                    'WHERE "makeMethodId" = %s AND "companyId" = %s AND "operationType" = \'Inspection\' '
                    'AND "inspectionDocumentId" IS DISTINCT FROM %s::text',
                    (inspection_plan_id, self.user_id, make_method_id, self.company_id, inspection_plan_id),
                )
            missing = self._q(
                'SELECT "order" FROM "methodOperation" WHERE "makeMethodId" = %s AND "companyId" = %s '
                'AND "operationType" = \'Inspection\' AND "inspectionDocumentId" IS NULL',
                (make_method_id, self.company_id),
            )
            if missing:
                raise CarbonReleaseError(
                    "inspection operations need an inspection plan: ops "
                    + ", ".join(str(int(m["order"])) for m in missing)
                )
            if status == "Active":
                return
            for v in versions:
                if v["status"] == "Active" and v["id"] != make_method_id:
                    self._q(
                        'UPDATE "makeMethod" SET "status" = \'Archived\', "updatedBy" = %s, "updatedAt" = now() '
                        'WHERE "id" = %s AND "companyId" = %s AND "status" = \'Active\'',
                        (self.user_id, v["id"], self.company_id),
                    )
            moved = self._q(
                'UPDATE "makeMethod" SET "status" = \'Active\', "updatedBy" = %s, "updatedAt" = now() '
                'WHERE "id" = %s AND "companyId" = %s AND "status" = \'Draft\' RETURNING "id"',
                (self.user_id, make_method_id, self.company_id),
            )
            if not moved:
                raise CarbonReleaseError("make method changed status during activation")

    def _activate_plan(self, plan_id: str, item_id: str) -> None:
        target = self._one(
            'SELECT "id", "partId", "status", COALESCE("rootInspectionDocumentId", "id") AS "root" '
            'FROM "inspectionDocument" WHERE "id" = %s AND "companyId" = %s',
            (plan_id, self.company_id),
        )
        if not target or target["partId"] != item_id:
            raise CarbonReleaseError(f"inspection plan {plan_id} is not a plan of item {item_id}")
        group = self._q(
            'SELECT "id", "status" FROM "inspectionDocument" WHERE "companyId" = %s '
            'AND ("id" = %s OR "rootInspectionDocumentId" = %s) ORDER BY "id" FOR UPDATE',
            (self.company_id, target["root"], target["root"]),
        )
        if target["status"] == "Active":
            return
        others = [g["id"] for g in group if g["id"] != plan_id]
        for g in group:
            if g["id"] != plan_id and g["status"] == "Active":
                self._q(
                    'UPDATE "inspectionDocument" SET "status" = \'Archived\', "updatedBy" = %s, "updatedAt" = now() '
                    'WHERE "id" = %s AND "companyId" = %s',
                    (self.user_id, g["id"], self.company_id),
                )
        self._q(
            'UPDATE "inspectionDocument" SET "status" = \'Active\', "updatedBy" = %s, "updatedAt" = now() '
            'WHERE "id" = %s AND "companyId" = %s',
            (self.user_id, plan_id, self.company_id),
        )
        if others:
            self._q(
                'UPDATE "itemInspectionDocumentAssignment" SET "inspectionDocumentId" = %s, "updatedBy" = %s, '
                '"updatedAt" = now() WHERE "inspectionDocumentId" = ANY(%s::text[]) AND "companyId" = %s',
                (plan_id, self.user_id, others, self.company_id),
            )
            self._q(
                'UPDATE "methodOperation" SET "inspectionDocumentId" = %s '
                'WHERE "inspectionDocumentId" = ANY(%s::text[]) AND "companyId" = %s',
                (plan_id, others, self.company_id),
            )

    # ---------- read back ----------

    def read_back(self, item_id: str) -> dict:
        """Same shape as ``HttpBackend.read_back`` (Carbon ids, minutes, floats), plus ``item``,
        our own ids per operation, and gauge names. JSON-serializable."""
        self.calls += 1
        out: dict[str, Any] = {"item_id": item_id, "make_method_id": None, "make_method_version": None,
                               "operations": [], "operation_ids": [], "inspection_plan_id": None,
                               "characteristics": []}
        with self.tx():
            item = self._item(item_id)
            out["item"] = {"part_number": item["readableId"], "revision": item["revision"],
                           "name": item["name"], "description": item["description"] or ""}
            mm = self._one(
                'SELECT "id", "version" FROM "makeMethod" WHERE "itemId" = %s AND "companyId" = %s '
                'AND "status" = \'Active\' ORDER BY "version" DESC LIMIT 1',
                (item_id, self.company_id),
            )
            if mm:
                out["make_method_id"], out["make_method_version"] = mm["id"], float(mm["version"])
                for r in self._q(
                    'SELECT "id", "order", "operationType", "description", "setupTime", "setupUnit", '
                    '"laborTime", "laborUnit", "machineTime", "machineUnit", "inspectionDocumentId", '
                    '"workCenterId", "processId", "customFields" FROM "methodOperation" '
                    'WHERE "makeMethodId" = %s AND "companyId" = %s ORDER BY "order", "id"',
                    (mm["id"], self.company_id),
                ):
                    ours = (r["customFields"] or {}).get(MFGR_KEY) or {}
                    out["operations"].append({
                        "seq": int(round(float(r["order"]))),
                        "work_center_id": r["workCenterId"],
                        "process_id": r["processId"],
                        "description": r["description"] or "",
                        "operation_type": r["operationType"],
                        "inspection_document_id": r["inspectionDocumentId"],
                        "setup_min": to_minutes(r["setupTime"], r["setupUnit"], "Total Hours"),
                        "run_min_per_part": to_minutes(r["laborTime"], r["laborUnit"], "Hours/Piece"),
                        "machine_min_per_part": to_minutes(r["machineTime"], r["machineUnit"], "Hours/Piece"),
                        "mfgr_work_center_id": ours.get("workCenterId"),
                        "mfgr_process_id": ours.get("processId"),
                        "feature_ids": list(ours.get("featureIds", [])),
                        "inspection_characteristic_ids": list(ours.get("inspectionCharacteristicIds", [])),
                    })
                    out["operation_ids"].append(r["id"])
            active = [g for g in self._plan_group(item, lock=False) if g["status"] == "Active"]
            if active:
                plan = max(active, key=lambda g: g["version"])
                out["inspection_plan_id"] = plan["id"]
                chars = []
                for f in self._feature_rows(plan["id"]):
                    s = {k: _jsonable(f[k]) for k in SAMPLING_COLS}
                    if s["samplingSampleSize"] is not None:
                        s["samplingSampleSize"] = int(s["samplingSampleSize"])
                    chars.append({
                        "id": f["label"],
                        "description": f["description"] or "",
                        "nominal": parse_num(f["nominalValue"]),
                        "plus": parse_num(f["tolerancePlus"]),
                        "minus": parse_num(f["toleranceMinus"]),
                        "unit": f["unit"],
                        "gauge_type_id": f["gaugeTypeId"],
                        "gauge": f["gauge"],
                        "sampling": s,
                    })
                out["characteristics"] = sorted(chars, key=lambda c: str(c["id"]))
        return out
