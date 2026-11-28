"""Print Carbon interface facts (table columns, enum values, storage buckets) from the test DB.

Read-only. Used to check the column and enum names the backends write against the pinned
Carbon version:
    uv run python testbench/carbon/schema_facts.py [table ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_hero import dsn  # noqa: E402

from mfgr.carbon.db_backend import connect  # noqa: E402

TABLES = ["methodMaterial", "methodOperation", "makeMethod", "material", "item", "location",
          "supplier", "supplierProcess", "itemReplenishment", "workCenter", "process"]


def main(tables: list[str]) -> None:
    c = connect(dsn())
    for t in tables:
        rows = c.run("SELECT column_name, data_type, udt_name, is_nullable, column_default FROM "
                     "information_schema.columns WHERE table_schema = 'public' AND table_name = :t "
                     "ORDER BY ordinal_position", t=t)
        print(f"== {t}" + ("" if rows else " (no such table)"))
        for name, dtype, udt, null, default in rows:
            print(f"  {name:<32} {udt if dtype == 'USER-DEFINED' else dtype:<28} "
                  f"{'null' if null == 'YES' else 'not null':<8} {default or ''}")
    enums = c.run("SELECT t.typname, string_agg(e.enumlabel, ' | ' ORDER BY e.enumsortorder) FROM pg_type t "
                  "JOIN pg_enum e ON e.enumtypid = t.oid JOIN pg_namespace n ON n.oid = t.typnamespace "
                  "WHERE n.nspname = 'public' GROUP BY t.typname ORDER BY t.typname")
    print("== enums")
    for name, labels in enums:
        if any(k in name.lower() for k in ("method", "material", "operation", "item", "procedure", "shape")):
            print(f"  {name}: {labels}")
    print("== storage buckets")
    for (b,) in c.run("SELECT id FROM storage.buckets ORDER BY id"):
        print("  ", b)
    print("== locations")
    for r in c.run('SELECT "id", "name" FROM "location" ORDER BY "name"'):
        print("  ", r)
    c.close()


if __name__ == "__main__":
    main(sys.argv[1:] or TABLES)
