"""Record both child output streams and propagate its exit status."""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report",type=Path)
    parser.add_argument("arguments",nargs=argparse.REMAINDER)
    args = parser.parse_args()
    with args.report.open("wb") as output:
        return subprocess.run([sys.executable,"-u",*args.arguments],stdout=output,stderr=subprocess.STDOUT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
