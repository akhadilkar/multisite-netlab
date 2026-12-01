#!/usr/bin/env python3
"""Merge several evaluation runs into one summary (e.g. batch A + batch B = 60 incidents).

Usage: python3 diagnose/summarize.py RUN_DIR [RUN_DIR ...] --out diagnose/results/final
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "diagnose"))
import evaluate  # noqa: E402  same scoring table as a single run


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    records = []
    for run in args.runs:
        lines = (Path(run) / "incidents.jsonl").read_text().splitlines()
        records += [json.loads(line) for line in lines if line.strip()]
    seeds = [r["seed"] for r in records]
    if len(seeds) != len(set(seeds)):
        print("Warning: some seeds appear twice, so some incidents are repeats.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sources.txt").write_text("\n".join(args.runs) + "\n")
    evaluate.summarise(records, out)
    print(f"\nWritten: {out / 'summary.md'}")


if __name__ == "__main__":
    main()
