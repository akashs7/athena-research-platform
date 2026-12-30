"""Compatibility entry point for INDmoney setup."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    sys.argv.insert(1, "indmoney")
    runpy.run_path(str(Path(__file__).with_name("setup_broker.py")), run_name="__main__")
