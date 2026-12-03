# Status and next steps

Where the project stands, so work can resume from the repository alone. Last updated: 2026-12-03.

## Done

| Part | State | Evidence |
|---|---|---|
| 1–5 Network: Site A, ISP, MPLS backbone, Site B, tunnels, BFD | ✅ | docs 01–08 |
| 6 Validation: 136 checks, about 2 s | ✅ | docs/09 |
| 7 Fault injector: 12 types, 163 targets; smoke test 12/12 | ✅ | docs/10 |
| 8 Diagnoser: 60/60, median 5.2 s | ✅ | `diagnose/results/final-60/summary.md` |
| 9 Monitoring: exporter, Go probe, Prometheus, Grafana | ✅ | docs/12, `docs/img/dashboard-faults.png` |
| 10 LLM triage: Gemini 4 Hydrogen 59/60, Gemini 3.5 Flash Lite 41/60, local qwen3:8b 3/20 (stopped) | ✅ | `triage/results/` |
| 11 Documentation: README, docs 00–13, troubleshooting log 1–16 | ✅ first full version | this folder |

## Finished LLM runs

All planned runs are complete: Gemini 4 Hydrogen (59/60), Gemini 3.5 Flash Lite (41/60), Gemini 3 Flash
(dev, 12/12), and local qwen3:8b, stopped after 20 of 60 (3/20, about 4 minutes per answer; see
`docs/13-llm-triage.md`).

## Rules for any future LLM runs

- New models must use the same prompt (`triage/triage.py`) and the same 60 incidents, so the comparison stays fair.
- A version 2 prompt (explanation before label; LDP-per-interface explicit in the YAML) is optional. If
  done: check it on the dev incidents, then report it **next to** version 1, and use new seeds for any new
  test incidents (seed ranges must not overlap; see log entry 16).

## Open questions

- Why some reverts need a redeploy (log entry 12), especially the p3 `CUST-B` filter fault.
- The trigger for the stale MPLS label route (log entry 11).

## Housekeeping before making the repository public

- Search the repo for secrets: `git grep -n -i -E "api[_-]?key|AIza|password"` (Grafana's lab password
  `netlab` in `monitoring/up.sh` is intentional and local only).
- `build/` (contains containerlab's generated CA keys) stays gitignored.
