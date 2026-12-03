# Status and next steps

Where the project stands, so work can resume from the repository alone. Last updated: 2026-12-03.

## Done

| Part | State | Evidence |
|---|---|---|
| 1–5 Network: Site A, ISP, MPLS backbone, Site B, tunnels, BFD | ✅ | docs 01–08 |
| 6 Validation: 136 checks, about 2 s | ✅ | docs/09 |
| 7 Fault injector: 12 types, 163 targets; smoke test 12/12 | ✅ | docs/10 |
| 8 Diagnoser: 60/60, median 5.2 s; offline replay 72/72 | ✅ | `diagnose/results/final-60/summary.md`, `tests/` |
| 9 Monitoring: exporter, Go probe, Prometheus, Grafana | ✅ | docs/12, `docs/img/dashboard-faults.png` |
| 10 LLM triage: Gemini 4 Hydrogen 59/60 (its one miss was my bug; correct on re-ask), Gemini 3.5 Flash Lite 41/60, local qwen3:8b 3/20 (stopped) | ✅ | `triage/results/`, docs/13 |
| 11 Documentation: README, docs 00–13, troubleshooting log 1–17, glossary | ✅ | this folder |
| Repository: MIT licence, offline tests + GitHub Actions, pinned Python packages, stage tags | ✅ | `LICENSE`, `tests/`, `.github/workflows/tests.yml`, `requirements.txt` |

## Rules for any future LLM runs

- New models must use the same prompt (`triage/triage.py`) and the same 60 incidents, so the comparison
  stays fair.
- A version 2 prompt (explanation before label; LDP-per-interface explicit in the YAML) is optional. If
  done: check it on the dev incidents, then report it **next to** version 1, and use new seeds for any new
  test incidents (seed ranges must not overlap; see log entry 16).

## Open questions

- Why some reverts need a redeploy (log entry 12), especially the p3 `CUST-B` filter fault.
- The trigger for the stale MPLS label route (log entry 11).

## Possible next steps

- **For reviewers:** a short demo recording (blind inject → validator fails → diagnose → reveal → revert),
  and a five-minute tour at the top of the README.
- **For learners:** a "one packet's journey" chapter (h1 → hb1, hop by hop, with the MPLS labels), try-it
  exercises per chapter, a network map generated from the YAML, and a code tour.
- Test on x86-64.

## Keeping it clean

- Secrets never go in the repo: the Gemini key lives outside it, in an environment variable. Check with
  `git grep -n -i -E "api[_-]?key|AIza"` before pushing.
- `build/` (generated configs and containerlab's CA keys) stays gitignored.
