#!/usr/bin/env python3
"""Score the LLM triage assistant on the same incidents the diagnoser was scored on.

For every saved incident it sends the evidence bundle (never the diagnoser's answer)
to the model, then compares the reply with the fault injector's ground truth.
It also measures grounding: the share of quoted lines that really appear in the
evidence the model was given, which catches invented "evidence".

Usage:
  python3 triage/score.py --provider ollama --model qwen3:8b
  python3 triage/score.py --provider gemini --model gemini-3.8-flash --rpm 5
  options: --runs DIR [DIR ...] (default: the final-60 sources), --limit N, --think,
           --resume RESULTS_DIR (continue an earlier run, e.g. the next day's quota)
Results: triage/results/<provider>-<model>-<time>/  answers.jsonl, summary.md
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "triage"), str(ROOT / "validate")]
import triage as T  # noqa: E402
import validate as V  # noqa: E402


def link_ends(topo, label):
    """Both ends of the link that node:interface sits on (a shared segment: just that member)."""
    node, ifname = label.split(":", 1)
    for (a, ai), (b, bi) in topo.p2p:
        if (node, ifname) in ((a, ai), (b, bi)):
            return {f"{a}:{ai}", f"{b}:{bi}"}
    return {label}


def location_ok(fault, truth, answer, topo):
    answer = answer.replace(" ", "")
    if fault in ("link-latency", "link-loss"):
        return answer in link_ends(topo, truth)
    if fault == "ospf-duplicate-router-id":
        return answer.split("=")[0] == truth.split("=")[0]
    if fault == "bgp-wrong-remote-as":
        node, rest = truth.split(">", 1)
        return answer.split(">")[0] == node and rest.split("(")[0] in answer
    if fault == "bgp-filter-block":
        node, plist = truth.split(":")[:2]
        return answer.split(":")[0] == node and plist in answer
    return answer == truth


def incidents(run_dirs):
    for run in run_dirs:
        for line in (Path(run) / "incidents.jsonl").read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                yield rec, Path(run) / "evidence" / f"{rec['id']}.json"


def summarise(rows, out_dir, title):
    lines = [f"# {title}", "", "| Fault type | Incidents | Type correct | Type + location correct | Diagnoser |",
             "|---|---|---|---|---|"]
    for t in sorted(T.FAULT_TYPES):
        rs = [r for r in rows if r["truth_fault"] == t]
        if rs:
            lines.append(f"| {t} | {len(rs)} | {sum(r['type_ok'] for r in rs)}/{len(rs)} | "
                         f"{sum(r['correct'] for r in rs)}/{len(rs)} | {sum(r['diag_correct'] for r in rs)}/{len(rs)} |")
    n = len(rows)
    correct = sum(r["correct"] for r in rows)
    quotes = sum(r["quotes"] for r in rows)
    grounded = sum(r["grounded"] for r in rows)
    times = sorted(r["seconds"] for r in rows)
    lines += ["",
              f"**Accuracy: {correct}/{n} incidents correct ({100 * correct / max(n, 1):.0f}%); "
              f"fault type alone {sum(r['type_ok'] for r in rows)}/{n}.**",
              f"Grounding: {grounded}/{quotes} quoted lines ({100 * grounded / max(quotes, 1):.0f}%) "
              f"appear verbatim in the evidence.",
              f"Unparseable replies: {sum(r['answer_fault'] == 'unparseable' for r in rows)}. "
              f"Median time per incident: {times[n // 2] if n else 0} s."]
    misses = [r for r in rows if not r["correct"]]
    if misses:
        lines += ["", "Misses:", ""] + [f"- {r['id']}: truth {r['truth_fault']} @ {r['truth_location']}; "
                                        f"answered {r['answer_fault']} @ {r['answer_location']}" for r in misses]
    text = "\n".join(lines)
    (out_dir / "summary.md").write_text(text + "\n")
    print("\n" + text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default="ollama", choices=["ollama", "gemini"])
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--runs", nargs="+", help="evaluation run folders (default: final-60 sources)")
    ap.add_argument("--limit", type=int, help="only the first N incidents (for a smoke test)")
    ap.add_argument("--rpm", type=float, default=0, help="max requests per minute (0 = no pacing)")
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--resume", help="results folder of an earlier run to continue")
    args = ap.parse_args()

    runs = args.runs or (ROOT / "diagnose" / "results" / "final-60" / "sources.txt").read_text().split()
    topo = V.Topology(yaml.safe_load(T.TOPOLOGY.read_text()))
    label = f"{args.provider}-{re.sub(r'[^A-Za-z0-9.]+', '_', args.model)}{'-think' if args.think else ''}"
    if args.resume:
        out_dir = Path(args.resume).resolve()  # accept a relative path, as printed by the stop message
        rows = [json.loads(l) for l in (out_dir / "answers.jsonl").read_text().splitlines() if l.strip()]
    else:
        out_dir = ROOT / "triage" / "results" / f"{label}-{time.strftime('%Y%m%d-%H%M%S')}"
        out_dir.mkdir(parents=True)
        rows = []
    done = {r["id"] for r in rows}
    todo = [(rec, path) for rec, path in incidents(runs) if rec["id"] not in done][:args.limit]
    print(f"{len(done)} incidents already answered; {len(todo)} to do now", flush=True)
    for i, (rec, path) in enumerate(todo, 1):
        started = time.time()
        print(f"[{i:>2}/{len(todo)}] asking {args.provider}/{args.model} about {rec['id']} ...", flush=True)
        bundle = json.loads(path.read_text())
        try:
            ans, _ = T.triage(bundle["raw"], bundle["result"]["symptoms"], args.provider, args.model, args.think)
        except Exception as e:  # e.g. the daily quota ran out: stop, don't score it as a miss
            print(f"\nStopped: the model call failed ({str(e)[:200]}).\n"
                  f"Nothing was recorded for {rec['id']}. Continue later with:\n"
                  f"  python3 triage/score.py --provider {args.provider} --model {args.model} "
                  f"--resume {out_dir.relative_to(ROOT)}" + (f" --rpm {args.rpm:g}" if args.rpm else ""), flush=True)
            break
        row = {"id": rec["id"], "truth_fault": rec["truth_fault"], "truth_location": rec["truth_location"],
               "answer_fault": ans["fault"], "answer_location": ans["location"],
               "type_ok": ans["fault"] == rec["truth_fault"], "diag_correct": rec["correct"],
               "grounded": ans["grounded"], "quotes": ans["quotes"], "seconds": ans["seconds"],
               "explanation": ans["explanation"], "quoted": ans["evidence"], "raw_reply": ans["raw_reply"]}
        row["correct"] = row["type_ok"] and location_ok(rec["truth_fault"], rec["truth_location"],
                                                        ans["location"], topo)
        rows.append(row)
        with (out_dir / "answers.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"[{i:>2}/{len(todo)}] {'OK  ' if row['correct'] else 'MISS'} truth {rec['truth_fault']} @ "
              f"{rec['truth_location']}  |  answered {ans['fault']} @ {ans['location']}  "
              f"({ans['seconds']} s, {ans['grounded']}/{ans['quotes']} quotes grounded)", flush=True)
        if args.rpm:
            time.sleep(max(0.0, 60 / args.rpm - (time.time() - started)))

    summarise(rows, out_dir, f"LLM triage: {args.provider} / {args.model}{' (thinking)' if args.think else ''}")
    print(f"\nResults: {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
