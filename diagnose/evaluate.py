#!/usr/bin/env python3
"""Score the diagnoser against the fault injector's ground truth over many incidents.

For each incident: inject a fault (fault types in rotation, targets picked by seed),
wait for symptoms, run the diagnoser, compare its answer with the ground truth, revert,
and wait until the network validates clean again (redeploying if it doesn't).
Each incident's evidence bundle is kept, so the LLM assistant can later be scored on
exactly the same incidents.

Scoring: a diagnosis is correct when the fault type matches and the location matches.
For latency and loss, which ping probes measure per link, naming the right link counts.

Usage:   python3 diagnose/evaluate.py [--incidents 60] [--seed 1000] [--settle 50]
Results: diagnose/results/<run>/  incidents.jsonl, summary.md, evidence/<incident>.json
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "faults"))
import inject  # noqa: E402  only for the list of fault types and the active-fault file

PY = sys.executable
TOPO = str(ROOT / "topology" / "netlab.yml")
LINK_LEVEL = {"link-latency", "link-loss"}


def sh(argv, quiet=True):
    return subprocess.run(argv, cwd=ROOT, capture_output=quiet, text=True)


def location_ok(fault, truth, diagnosed):
    if truth == diagnosed:
        return True
    return fault in LINK_LEVEL and "<->" in diagnosed and truth in diagnosed.split("<->")


def recover():
    """Revert, then wait for a clean validation; redeploy if the network doesn't come back."""
    sh([PY, "faults/inject.py", "revert"])
    if sh([PY, "validate/validate.py", TOPO, "--wait", "150"]).returncode == 0:
        return "recovered"
    sh(["./deploy.sh", TOPO])
    return "redeployed"


def summarise(records, run_dir):
    types = sorted(inject.FAULTS)
    lines = ["| Fault type | Incidents | Type correct | Type + location correct |", "|---|---|---|---|"]
    perfect = 0
    for t in types:
        rs = [r for r in records if r["truth_fault"] == t]
        if not rs:
            continue
        typ, full = sum(r["type_ok"] for r in rs), sum(r["correct"] for r in rs)
        perfect += full == len(rs)
        lines.append(f"| {t} | {len(rs)} | {typ}/{len(rs)} | {full}/{len(rs)} |")
    n, full = len(records), sum(r["correct"] for r in records)
    lines += ["", f"**Overall: {full}/{n} incidents correct ({100 * full / max(n, 1):.0f}%); "
                  f"{perfect}/{len({r['truth_fault'] for r in records})} fault types diagnosed correctly "
                  f"in every incident.**",
              f"Median diagnosis time: {sorted(r['elapsed_s'] for r in records)[n // 2]} s."]
    misses = [r for r in records if not r["correct"]]
    if misses:
        lines += ["", "Misses:", ""] + [f"- {r['id']}: truth {r['truth_fault']} @ {r['truth_location']}, "
                                        f"diagnosed {r['diag_fault']} @ {r['diag_location']}" for r in misses]
    text = "\n".join(lines)
    (run_dir / "summary.md").write_text(text + "\n")
    print("\n" + text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--incidents", type=int, default=60)
    ap.add_argument("--seed", type=int, default=1000, help="base seed; incident i uses seed+i")
    ap.add_argument("--settle", type=int, default=50, help="seconds between injecting and diagnosing")
    args = ap.parse_args()

    run_dir = ROOT / "diagnose" / "results" / time.strftime("run-%Y%m%d-%H%M%S")
    (run_dir / "evidence").mkdir(parents=True)
    types = sorted(inject.FAULTS)
    records = []
    if inject.STATE.exists():
        print("A fault was still active: reverting it first.")
        recover()

    for i in range(args.incidents):
        fault, seed = types[i % len(types)], args.seed + i
        sh([PY, "faults/inject.py", "inject", fault, "--seed", str(seed), "--blind"])
        truth = json.loads(inject.STATE.read_text())
        time.sleep(args.settle)

        evidence = run_dir / "evidence" / f"{truth['id']}.json"
        p = sh([PY, "diagnose/diagnose.py", TOPO, "--json", "--save", str(evidence)])
        result = json.loads(p.stdout) if p.returncode == 0 else {"verdict": "error", "diagnosis": None,
                                                                  "elapsed_s": 0}
        d = result.get("diagnosis") or {}
        rec = {"id": truth["id"], "seed": seed, "truth_fault": truth["fault"], "truth_location": truth["target"],
               "diag_fault": d.get("fault", result["verdict"]), "diag_location": d.get("location", "-"),
               "elapsed_s": result.get("elapsed_s", 0)}
        rec["type_ok"] = rec["diag_fault"] == rec["truth_fault"]
        rec["correct"] = rec["type_ok"] and location_ok(rec["truth_fault"], rec["truth_location"], rec["diag_location"])
        rec["recovery"] = recover()
        records.append(rec)
        with (run_dir / "incidents.jsonl").open("a") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"[{i + 1:>2}/{args.incidents}] {'OK  ' if rec['correct'] else 'MISS'} "
              f"truth {rec['truth_fault']} @ {rec['truth_location']}  |  "
              f"diagnosed {rec['diag_fault']} @ {rec['diag_location']}  ({rec['recovery']})", flush=True)

    summarise(records, run_dir)
    print(f"\nResults: {run_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
