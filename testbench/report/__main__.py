"""python -m testbench.report --parts <synth dir> [--run <e2e run dir>] [--golden <dir>] [--out <dir>]"""

import argparse
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m testbench.report")
    ap.add_argument("--parts", required=True)
    ap.add_argument("--run")
    ap.add_argument("--golden")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    from testbench.report.build import build

    print(build(a.parts, a.run, golden=a.golden, out=a.out, workers=a.workers))
    return 0


if __name__ == "__main__":
    sys.exit(main())
