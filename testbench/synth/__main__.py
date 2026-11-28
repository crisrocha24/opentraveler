"""python -m testbench.synth (see cli.py; the worker lives there so spawn-based pools can import it)."""

import sys

from testbench.synth.cli import main

if __name__ == "__main__":
    sys.exit(main())
