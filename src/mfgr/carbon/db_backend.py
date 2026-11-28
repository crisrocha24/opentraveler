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
work center, method operation) and the inspection plan is found by its name
inside the item's plan version group. Every replace is a diff (update / insert
/ delete by key), so writing the same input twice leaves the same rows with the
same ids.

Only routing operations and the inspection plan are managed. Bill-of-material
lines (``methodMaterial``) are not written; a new method version starts with
none.

Connection: a psycopg DSN with rights on Carbon's ``public`` schema (on the test
instance this is the ``postgres`` role, which bypasses RLS).
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from mfgr.carbon.base import CarbonBackend
from mfgr.model import Characteristic, Operation, PartInput, SamplingRule, ShopConfig, WorkCenter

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


class CarbonReleaseError(RuntimeError):
    """A release input that Carbon's own rules would refuse, or a broken invariant."""


def operation_type_for(kind: str) -> str:
    return KIND_TO_OPERATION_TYPE.get(kind, "Process")


def to_minutes(value: Any, unit: str | None) -> float:
    """Normalize a Carbon time + ``factor`` unit to minutes (per piece, or total for setup)."""
    v = float(value or 0)
    match unit:
        case "Total Minutes" | "Minutes/Piece":
            return v
        case "Total Hours" | "Hours/Piece":
            return v * 60.0
        case "Seconds/Piece":
            return v / 60.0
        case "Minutes/100 Pieces":
            return v / 100.0
        case "Minutes/1000 Pieces":
            return v / 1000.0
        case "Hours/100 Pieces":
            return v * 60.0 / 100.0
        case "Hours/1000 Pieces":
            return v * 60.0 / 1000.0
        case "Pieces/Hour":
            return 60.0 / v if v > 0 else 0.0
        case "Pieces/Minute":
            return 1.0 / v if v > 0 else 0.0
        case None:
            return v
    raise CarbonReleaseError(f"unknown Carbon time unit {unit!r}")


def num_text(x: float) -> str:
    """Numbers go into Carbon's text tolerance columns as plain decimals, never exponent form."""
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def sampling_to_carbon(rule: SamplingRule) -> dict[str, Any]:
    """Our sampling rule -> inspectionFeature sampling columns (round-trips via ``sampling_from_carbon``)."""
    cols: dict[str, Any] = {
        "samplingPlanType": None, "samplingSampleSize": None, "samplingPercentage": None,
        "samplingAql": None, "samplingInspectionLevel": None, "samplingSeverity": None,
    }
    match rule.kind:
        case "all":
            cols["samplingPlanType"] = "All"
        case "first_last":
            # Carbon has no first+last plan; "First" with a sample of 2 is the closest and is
            # read back as first_last. The inspector sees "first 2 pieces".
            cols["samplingPlanType"] = "First"
            cols["samplingSampleSize"] = 2
        case "every_n":
            if not rule.n or rule.n < 1:
                raise CarbonReleaseError("every_n sampling needs n >= 1")
            cols["samplingPlanType"] = "Percentage"
            cols["samplingPercentage"] = Decimal(100) / Decimal(rule.n)
        case "aql":
            if rule.aql is None:
                raise CarbonReleaseError("aql sampling needs an aql value")
            cols["samplingPlanType"] = "AQL"
            cols["samplingAql"] = Decimal(str(rule.aql))
            cols["samplingInspectionLevel"] = "II"
            cols["samplingSeverity"] = "Normal"
    return cols


def sampling_from_carbon(row: dict) -> dict[str, Any]:
    t = row.get("samplingPlanType")
    if t == "All" or t is None:
        return {"kind": "all", "n": None, "aql": None}
    if t == "First":
        if row.get("samplingSampleSize") == 2:
            return {"kind": "first_last", "n": None, "aql": None}
        return {"kind": "first", "n": row.get("samplingSampleSize"), "aql": None}
    if t == "Percentage":
        pct = float(row.get("samplingPercentage") or 0)
        return {"kind": "every_n", "n": round(100.0 / pct) if pct > 0 else None, "aql": None}
    if t == "AQL":
        return {"kind": "aql", "n": None, "aql": float(row["samplingAql"]) if row.get("samplingAql") is not None else None}
    return {"kind": str(t), "n": None, "aql": None}


def plan_name(readable_id: str, revision: str) -> str:
    return f"{readable_id} rev {revision} inspection plan"


class DbBackend(CarbonBackend):
    def __init__(
        self,
        dsn: str,
        company_id: str | None = None,
        user_id: str | None = None,
        location_id: str | None = None,
        connect_timeout: int = 10,
    ) -> None:
        # autocommit: each `with conn.transaction()` below is then a real transaction, never a savepoint.
        self.conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=connect_timeout, autocommit=True)
        self.company_id = company_id or self._only_company()
        self.user_id = user_id or self._company_user()
        self._location_id = location_id
        self._shop_kinds: dict[str, str] = {}  # our work center id -> kind

    # ---------- context ----------

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "DbBackend":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _q(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else []

    def _one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        rows = self._q(sql, params)
        return rows[0] if rows else None

    def _only_company(self) -> str:
        with self.conn.transaction():
            rows = self._q('SELECT "id" FROM "company" ORDER BY "createdAt" LIMIT 2')
        if len(rows) != 1:
            raise CarbonReleaseError(
                f"expected exactly one company on the test instance, found {len(rows)}; pass company_id"
            )
        return rows[0]["id"]

    def _company_user(self) -> str:
        with self.conn.transaction():
            row = self._one(
                'SELECT "userId" FROM "userToCompany" WHERE "companyId" = %s AND "role" = \'employee\' '
                'ORDER BY "userId" LIMIT 1',
                (self.company_id,),
            )
        if not row:
            raise CarbonReleaseError("no employee user in the company; pass user_id")
        return row["userId"]

    def _lock(self, key: str) -> None:
        self._q("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mfgr:{self.company_id}:{key}",))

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
        out: dict[str, str] = {}
        with self.conn.transaction():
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
                self._q(
                    'INSERT INTO "workCenterProcess" ("workCenterId", "processId", "companyId", "createdBy") '
                    'SELECT %s, %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM "workCenterProcess" '
                    'WHERE "workCenterId" = %s AND "processId" = %s AND "companyId" = %s)',
                    (wc_id, out[PROCESS_KEY_PREFIX + wc.process_id], self.company_id, self.user_id,
                     wc_id, out[PROCESS_KEY_PREFIX + wc.process_id], self.company_id),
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
            '"companyId", "createdBy") VALUES (%s, %s, %s, %s, %s, %s) RETURNING "id"',
            (wc.process_name, ptype, RUN_UNIT, json.dumps({MFGR_KEY: {"id": pid}}), self.company_id, self.user_id),
        )
        return row["id"]

    def _ensure_work_center(self, wc: WorkCenter, location_id: str) -> str:
        want = (wc.name, Decimal(str(wc.labor_rate_per_hr)), Decimal(str(wc.machine_rate_per_hr)))
        row = self._one(
            'SELECT "id", "name", "laborRate", "machineRate" FROM "workCenter" WHERE "companyId" = %s '
            "AND \"customFields\"->'mfgr'->>'id' = %s",
            (self.company_id, wc.id),
        )
        if row:
            have = (row["name"], Decimal(row["laborRate"]), Decimal(row["machineRate"]))
            if have != want:
                self._q(
                    'UPDATE "workCenter" SET "name" = %s, "laborRate" = %s, "machineRate" = %s, '
                    '"updatedBy" = %s, "updatedAt" = now() WHERE "id" = %s AND "companyId" = %s',
                    (*want, self.user_id, row["id"], self.company_id),
                )
            return row["id"]
        row = self._one(
            'INSERT INTO "workCenter" ("name", "description", "locationId", "laborRate", "machineRate", '
            '"overheadRate", "defaultStandardFactor", "customFields", "companyId", "createdBy") '
            'VALUES (%s, %s, %s, %s, %s, 0, %s, %s, %s, %s) RETURNING "id"',
            (wc.name, wc.kind, location_id, want[1], want[2], RUN_UNIT,
             json.dumps({MFGR_KEY: {"id": wc.id, "kind": wc.kind}}), self.company_id, self.user_id),
        )
        return row["id"]

    # ---------- part ----------

    def upsert_part(self, part: PartInput) -> str:
        name = (part.description or part.part_number).strip()
        with self.conn.transaction():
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
                'INSERT INTO "part" ("id", "companyId", "createdBy") SELECT %s, %s, %s '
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
        """Lock every make-method version of the item, in id order (the order Carbon's activation takes)."""
        return self._q(
            'SELECT "id", "version", "status", "changeOrderId" FROM "makeMethod" '
            'WHERE "itemId" = %s AND "companyId" = %s ORDER BY "id" FOR UPDATE',
            (item_id, self.company_id),
        )

    # ---------- make method ----------

    def draft_make_method(self, item_id: str) -> str:
        with self.conn.transaction():
            self._item(item_id)
            versions = self._lock_item_methods(item_id)
            drafts = [v for v in versions if v["status"] == "Draft" and v["changeOrderId"] is None]
            if drafts:
                return max(drafts, key=lambda v: v["version"])["id"]
            next_version = max((v["version"] for v in versions), default=Decimal(0)) + 1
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

    def replace_operations(self, make_method_id: str, ops: list[Operation], wc_map: dict[str, str]) -> list[str]:
        seqs = [o.seq for o in ops]
        if len(set(seqs)) != len(seqs):
            raise CarbonReleaseError("operation seq numbers must be unique")
        rows_wanted: list[dict] = []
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
            kind = self._shop_kinds.get(op.work_center_id) or self._kind_of(wc_map[op.work_center_id])
            otype = operation_type_for(kind)
            for label, v in (("setup", op.setup_min), ("run", op.run_min_per_part), ("machine", op.machine_min_per_part)):
                if v is None or v < 0:
                    raise CarbonReleaseError(f"op {op.seq}: {label} time must be >= 0")
            rows_wanted.append({
                "order": float(op.seq),
                "operationType": otype,
                "processId": wc_map[pkey],
                "workCenterId": wc_map[op.work_center_id],
                "description": op.description,
                "setupTime": Decimal(str(op.setup_min)), "setupUnit": SETUP_UNIT,
                "laborTime": Decimal(str(op.run_min_per_part)), "laborUnit": RUN_UNIT,
                "machineTime": Decimal(str(op.machine_min_per_part)), "machineUnit": RUN_UNIT,
                "customFields": {MFGR_KEY: {
                    "seq": op.seq,
                    "featureIds": list(op.feature_ids),
                    "inspectionCharacteristicIds": list(op.inspection_characteristic_ids),
                }},
            })

        cols = ["operationType", "processId", "workCenterId", "description", "setupTime", "setupUnit",
                "laborTime", "laborUnit", "machineTime", "machineUnit", "customFields"]
        with self.conn.transaction():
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
            wanted_orders = {w["order"] for w in rows_wanted}
            extra += [r["id"] for o, r in by_order.items() if o not in wanted_orders]
            if extra:
                self._q(
                    'DELETE FROM "methodOperation" WHERE "id" = ANY(%s) AND "companyId" = %s AND "makeMethodId" = %s',
                    (extra, self.company_id, make_method_id),
                )
            ids: list[str] = []
            for w in rows_wanted:
                cur = by_order.get(w["order"])
                if cur is not None:
                    changed = any(cur[c] != w[c] for c in cols)
                    if changed:
                        self._q(
                            'UPDATE "methodOperation" SET ' + ", ".join(f'"{c}" = %s' for c in cols)
                            + ', "updatedBy" = %s, "updatedAt" = now() WHERE "id" = %s AND "companyId" = %s',
                            (*[json.dumps(w[c]) if c == "customFields" else w[c] for c in cols],
                             self.user_id, cur["id"], self.company_id),
                        )
                    ids.append(cur["id"])
                else:
                    row = self._one(
                        'INSERT INTO "methodOperation" ("makeMethodId", "order", "operationOrder", '
                        + ", ".join(f'"{c}"' for c in cols)
                        + ', "companyId", "createdBy") VALUES (%s, %s, \'After Previous\', '
                        + ", ".join(["%s"] * len(cols)) + ", %s, %s) RETURNING \"id\"",
                        (make_method_id, w["order"],
                         *[json.dumps(w[c]) if c == "customFields" else w[c] for c in cols],
                         self.company_id, self.user_id),
                    )
                    ids.append(row["id"])
        return ids

    # ---------- inspection plan ----------

    def _plan_group(self, item: dict) -> list[dict]:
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
            'AND ("id" = %s OR "rootInspectionDocumentId" = %s) ORDER BY "id" FOR UPDATE',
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

    def _wanted_features(self, chars: list[Characteristic]) -> list[dict]:
        ids = [c.id for c in chars]
        if len(set(ids)) != len(ids):
            raise CarbonReleaseError("characteristic ids must be unique")
        out = []
        for c in chars:
            if c.plus < 0 or c.minus < 0:
                raise CarbonReleaseError(f"{c.id}: tolerances are magnitudes and must be >= 0")
            out.append({
                "label": c.id,
                "description": c.description,
                "nominalValue": num_text(c.nominal),
                "tolerancePlus": num_text(c.plus),
                "toleranceMinus": num_text(c.minus),
                "unit": c.unit,
                "type": "Measurement",
                "gaugeTypeId": self._gauge_type(c.gauge),
                **sampling_to_carbon(c.sampling),
            })
        return out

    FEATURE_COLS = ["description", "nominalValue", "tolerancePlus", "toleranceMinus", "unit", "type",
                    "gaugeTypeId", "samplingPlanType", "samplingSampleSize", "samplingPercentage",
                    "samplingAql", "samplingInspectionLevel", "samplingSeverity"]

    @classmethod
    def _same_feature(cls, have: dict, want: dict) -> bool:
        for c in cls.FEATURE_COLS:
            a, b = have.get(c), want.get(c)
            if isinstance(a, Decimal) or isinstance(b, Decimal):
                if (a is None) != (b is None) or (a is not None and abs(Decimal(a) - Decimal(b)) > Decimal("1e-9")):
                    return False
            elif a != b:
                return False
        return True

    def replace_inspection_plan(self, item_id: str, chars: list[Characteristic]) -> str:
        with self.conn.transaction():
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
            if drafts:
                plan_id = max(drafts, key=lambda v: v["version"])["id"]
            elif group:
                root = min(group, key=lambda v: v["version"])
                root_id = self._one(
                    'SELECT COALESCE("rootInspectionDocumentId", "id") AS "root" FROM "inspectionDocument" '
                    'WHERE "id" = %s AND "companyId" = %s', (root["id"], self.company_id))["root"]
                plan_id = self._one(
                    'INSERT INTO "inspectionDocument" ("name", "partId", "version", "status", '
                    '"rootInspectionDocumentId", "companyId", "createdBy") '
                    'VALUES (%s, %s, %s, \'Draft\', %s, %s, %s) RETURNING "id"',
                    (plan_name(item["readableId"], item["revision"] or "0"), item_id,
                     max(v["version"] for v in group) + 1, root_id, self.company_id, self.user_id),
                )["id"]
            else:
                plan_id = self._one(
                    'INSERT INTO "inspectionDocument" ("name", "partId", "version", "status", "companyId", "createdBy") '
                    'VALUES (%s, %s, 1, \'Draft\', %s, %s) RETURNING "id"',
                    (plan_name(item["readableId"], item["revision"] or "0"), item_id, self.company_id, self.user_id),
                )["id"]

            have = {h["label"]: h for h in self._feature_rows(plan_id)}
            have_order = [h for h in have]
            wanted_labels = [w["label"] for w in wanted]
            gone = [h["id"] for lbl, h in have.items() if lbl not in wanted_labels]
            # Order is part of the plan: if surviving rows are out of order, rebuild them.
            surviving = [lbl for lbl in have_order if lbl in wanted_labels]
            if surviving != [lbl for lbl in wanted_labels if lbl in have]:
                gone += [have[lbl]["id"] for lbl in surviving]
                for lbl in surviving:
                    del have[lbl]
            if gone:
                self._q(
                    'DELETE FROM "inspectionFeature" WHERE "id" = ANY(%s) AND "companyId" = %s '
                    'AND "inspectionDocumentId" = %s',
                    (gone, self.company_id, plan_id),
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
                        + ", %s, %s, clock_timestamp() + make_interval(secs => %s))",
                        (plan_id, w["label"], *[w[c] for c in cols], self.company_id, self.user_id, i * 1e-6),
                    )
        return plan_id

    # ---------- activate ----------

    def activate(self, make_method_id: str, inspection_plan_id: str) -> None:
        with self.conn.transaction():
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
                    'AND "inspectionDocumentId" IS DISTINCT FROM %s',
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
            others = [v["id"] for v in versions if v["status"] == "Active" and v["id"] != make_method_id]
            if others:
                self._q(
                    'UPDATE "makeMethod" SET "status" = \'Archived\', "updatedBy" = %s, "updatedAt" = now() '
                    'WHERE "id" = ANY(%s) AND "companyId" = %s AND "status" = \'Active\'',
                    (self.user_id, others, self.company_id),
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
        archive = [g["id"] for g in group if g["id"] != plan_id and g["status"] == "Active"]
        if archive:
            self._q(
                'UPDATE "inspectionDocument" SET "status" = \'Archived\', "updatedBy" = %s, "updatedAt" = now() '
                'WHERE "id" = ANY(%s) AND "companyId" = %s',
                (self.user_id, archive, self.company_id),
            )
        self._q(
            'UPDATE "inspectionDocument" SET "status" = \'Active\', "updatedBy" = %s, "updatedAt" = now() '
            'WHERE "id" = %s AND "companyId" = %s',
            (self.user_id, plan_id, self.company_id),
        )
        if others:
            self._q(
                'UPDATE "itemInspectionDocumentAssignment" SET "inspectionDocumentId" = %s, "updatedBy" = %s, '
                '"updatedAt" = now() WHERE "inspectionDocumentId" = ANY(%s) AND "companyId" = %s',
                (plan_id, self.user_id, others, self.company_id),
            )
            self._q(
                'UPDATE "methodOperation" SET "inspectionDocumentId" = %s '
                'WHERE "inspectionDocumentId" = ANY(%s) AND "companyId" = %s',
                (plan_id, others, self.company_id),
            )

    # ---------- read back ----------

    def read_back(self, item_id: str) -> dict:
        with self.conn.transaction():
            item = self._item(item_id)
            mm = self._one(
                'SELECT "id", "version", "status" FROM "makeMethod" WHERE "itemId" = %s AND "companyId" = %s '
                'AND "status" = \'Active\' ORDER BY "version" DESC LIMIT 1',
                (item_id, self.company_id),
            )
            ops: list[dict] = []
            if mm:
                for r in self._q(
                    'SELECT o."id", o."order", o."operationType", o."description", o."setupTime", o."setupUnit", '
                    'o."laborTime", o."laborUnit", o."machineTime", o."machineUnit", o."inspectionDocumentId", '
                    'o."customFields", w."customFields" AS "wcFields", p."customFields" AS "pFields", '
                    'o."workCenterId", o."processId" '
                    'FROM "methodOperation" o '
                    'LEFT JOIN "workCenter" w ON w."id" = o."workCenterId" AND w."companyId" = o."companyId" '
                    'LEFT JOIN "process" p ON p."id" = o."processId" AND p."companyId" = o."companyId" '
                    'WHERE o."makeMethodId" = %s AND o."companyId" = %s ORDER BY o."order", o."id"',
                    (mm["id"], self.company_id),
                ):
                    ours = (r["customFields"] or {}).get(MFGR_KEY, {})
                    ops.append({
                        "carbon_id": r["id"],
                        "seq": int(r["order"]) if float(r["order"]).is_integer() else float(r["order"]),
                        "operation_type": r["operationType"],
                        "work_center_id": ((r["wcFields"] or {}).get(MFGR_KEY) or {}).get("id", r["workCenterId"]),
                        "process_id": ((r["pFields"] or {}).get(MFGR_KEY) or {}).get("id", r["processId"]),
                        "description": r["description"],
                        "setup_min": to_minutes(r["setupTime"], r["setupUnit"]),
                        "run_min_per_part": to_minutes(r["laborTime"], r["laborUnit"]),
                        "machine_min_per_part": to_minutes(r["machineTime"], r["machineUnit"]),
                        "feature_ids": list(ours.get("featureIds", [])),
                        "inspection_characteristic_ids": list(ours.get("inspectionCharacteristicIds", [])),
                        "inspection_plan_id": r["inspectionDocumentId"],
                    })
            plan = None
            group = [g for g in self._plan_group(item) if g["status"] == "Active"]
            if group:
                p = group[0]
                plan = {
                    "carbon_id": p["id"],
                    "version": float(p["version"]),
                    "status": p["status"],
                    "characteristics": [
                        {
                            "id": f["label"],
                            "description": f["description"],
                            "nominal": float(f["nominalValue"]) if f["nominalValue"] not in (None, "") else None,
                            "plus": float(f["tolerancePlus"]) if f["tolerancePlus"] not in (None, "") else None,
                            "minus": float(f["toleranceMinus"]) if f["toleranceMinus"] not in (None, "") else None,
                            "unit": f["unit"],
                            "gauge": f["gauge"],
                            "sampling": sampling_from_carbon(f),
                        }
                        for f in self._feature_rows(p["id"])
                    ],
                }
        return {
            "item": {
                "carbon_id": item["id"],
                "part_number": item["readableId"],
                "revision": item["revision"],
                "name": item["name"],
                "description": item["description"] or "",
            },
            "make_method": None if mm is None else {
                "carbon_id": mm["id"], "version": float(mm["version"]), "status": mm["status"],
            },
            "operations": ops,
            "inspection_plan": plan,
        }
