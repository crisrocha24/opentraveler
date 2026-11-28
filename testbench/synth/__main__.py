"""CLI: python -m testbench.synth --n 1000 --seed 1 --out <dir> [--validate] [--workers 8]"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path


def _gen(args):
    index, seed, out, validate = args
    from testbench.synth import generate_one

    t0 = time.time()
    try:
        truth = generate_one(index, seed, out)
    except Exception as e:
        return {"index": index, "ok": False, "error": f"generate: {type(e).__name__}: {e}"}
    rec = {"index": index, "part_id": truth["part_id"], "family": truth["family"], "ok": True,
           "gen_s": round(time.time() - t0, 3)}
    if validate:
        from testbench.synth.validate import validate_part

        v = validate_part(str(Path(out) / "parts" / truth["step_file"]), truth)
        rec["ok"] = v["ok"]
        rec["validation"] = v
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m testbench.synth")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--start", type=int, default=0, help="first part index")
    ap.add_argument("--out", required=True)
    ap.add_argument("--validate", action="store_true", help="re-measure every STEP against its truth")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(i, a.seed, str(out), a.validate) for i in range(a.start, a.start + a.n)]
    recs = []
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, a.workers)) as ex:
        futs = [ex.submit(_gen, j) for j in jobs]
        for k, f in enumerate(as_completed(futs), 1):
            r = f.result()
            recs.append(r)
            if not r["ok"]:
                bad = [c["name"] for c in r.get("validation", {}).get("checks", []) if not c["ok"]]
                print(f"FAIL {r.get('part_id', r['index'])}: {r.get('error') or r.get('validation', {}).get('error') or bad}",
                      flush=True)
            if k % 50 == 0:
                print(f"{k}/{len(jobs)} parts", flush=True)
    recs.sort(key=lambda r: r["index"])
    nok = sum(r["ok"] for r in recs)
    summary = {"n": len(recs), "seed": a.seed, "ok": nok, "validated": a.validate,
               "seconds": round(time.time() - t0, 1), "parts": recs}
    (out / "synth_summary.json").write_text(json.dumps(summary, indent=1))
    label = "generated+validated" if a.validate else "generated"
    print(f"{label}: {nok}/{len(recs)} ok in {summary['seconds']} s -> {out}")
    return 0 if nok == len(recs) else 1


if __name__ == "__main__":
    sys.exit(main())
