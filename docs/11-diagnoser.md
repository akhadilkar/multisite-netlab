# 11 · The diagnoser: from symptoms to a named fault, and how I measured it

## Goal

The validator says **what** is broken ("a-core1 has lost its neighbor on eth2"). An on-call engineer
needs **why** and **where** ("a-acc1's eth1 is configured for area 99; the design says area 1"). The
diagnoser automates that step, and the evaluation measures how often it is right against the injector's
ground truth.

## Concepts

### Symptom vs root cause
One fault usually causes many symptoms. A wrong OSPF area on one interface can fail an adjacency check,
several route checks and three path checks. Diagnosis means finding the **single deviation that
explains all of them**.

### Two kinds of evidence
- **Configuration faults** (wrong area, timers, AS number, filters, LDP missing) leave a trace in the
  running configuration. Compare it **line by line with the design intent** and the deviation names
  itself.
- **Data-plane faults** (latency, loss) leave no trace in any config. The only way to find them is to
  **measure**: here, 20 pings across every cabled link.

### Measuring a classifier honestly
- **Accuracy** = correct answers / incidents, and "correct" must be defined before looking at results.
- **Dev and test sets:** tune on one set of incidents, report on another that the tuning never saw.
  Tuning and reporting on the same set measures memory, not skill.
- **Sample size:** 5 incidents per fault type is enough to catch a rule that is broken, not enough to
  claim a precise error rate.

**To go deeper:** Google SRE book, chapter 12 *"Effective Troubleshooting"* (free online);
any introduction to *"train/validation/test split"*; video search *"network troubleshooting methodology
bottom-up"*.
**Practice:** take one failing check from a validator run and write down every root cause that could
explain it before looking at the diagnosis.

## How it works

```mermaid
flowchart LR
    v["validator:<br/>failing checks (symptoms)"] --> rules
    c["running configs,<br/>OSPF router IDs + neighbors,<br/>interface flags + MTUs"] --> rules
    p["20 pings across<br/>every cabled link"] --> rules
    y["design intent<br/>(netlab.yml)"] --> rules
    rules["6 rules:<br/>router IDs · OSPF interfaces · BGP ·<br/>LDP · links · probes"] --> out["fault type + location<br/>+ evidence lines + why"]
```

The six rules, in order:
1. **Router IDs:** `show ip ospf` reports an ID that isn't this router's design ID → duplicate router ID
   (and whose ID it took).
2. **OSPF interfaces:** area, hello/dead timers, network type and authentication in the running config,
   each compared with the YAML.
3. **BGP:** a neighbor's `remote-as` differs from the design; a prefix-list contains a `deny` entry the
   design doesn't have.
4. **LDP:** a backbone interface missing under `mpls ldp`.
5. **Links:** an interface without the `UP` flag (shut down) or with an MTU other than 9500.
6. **Probes:** 3–19 of 20 pings lost → loss; average RTT above 50 ms → latency. All 20 lost is an outage,
   which the other rules explain. On the shared segment, it names the member common to every bad pair.

Each finding comes with the evidence lines that support it and a one-sentence explanation of why that
fault breaks things. `--save` writes the result plus **all raw command output** (the "evidence bundle"),
which is what the LLM assistant reads in [chapter 13](13-llm-triage.md).

## The evaluation

`diagnose/evaluate.py` runs the full loop unattended:
**inject (blind) → wait 50 s → diagnose → score against ground truth → revert → validate → redeploy if
the network did not recover.** Fault types rotate, so every type gets equal coverage; incident *i* uses
seed + *i*, so every run is reproducible.

Scoring rules (fixed before the runs):
- Correct = right fault type **and** right location.
- For latency and loss, either end of the right link counts. Pings measure a link, not one side of it.
- For everything else the location must be exact: the misconfigured side, the shut interface, the
  router whose ID is wrong, the neighbor with the wrong AS, the prefix-list with the bad entry.

| Set | Incidents | Seeds | Result |
|---|---|---|---|
| Dev (trial run before the final runs) | 12 | 1000–1011 | 12/12 |
| **Test** | **60** (5 per fault type) | 1000–1023 and 1024–1059 | **60/60, median 5.2 s** |

**60/60 correct across all 12 fault types; median diagnosis time 5.2 s** (range 4.0–18.0 s).

## Offline replay and tests

Every incident's evidence bundle is committed, so the diagnoser can be re-run **without the lab**:

```bash
python3 diagnose/diagnose.py --replay diagnose/results/run-20261201-072503/evidence/20261201-080904-link-loss.json
python3 -m unittest discover -s tests -v
```

`--replay` runs the six rules on the saved command output (the validator's symptoms are taken from the
bundle as recorded). The tests in `tests/test_offline.py`:
- replay all **72** saved incidents (12 dev + 60 test) and check each against the ground truth **and**
  against what the live run recorded: 72/72;
- check that link probes are numbered the same way in every Python process, and that a bundle numbered in
  another order is realigned correctly (the bug in [log entry 17](troubleshooting-log.md#17-a-python-sets-order-mislabelled-a-link-probe));
- check that the LLM's evidence text labels the lossy probe correctly;
- render the YAML into a config for every router.

GitHub Actions runs them, and builds the Go probe, on every push (`.github/workflows/tests.yml`), so
anyone can check the 60/60 without building the lab.

Writing the replay test is how I found that bug: on its first run, 71 of 72 replays matched and one did
not.

## Design decisions and trade-offs

- **Rules, not machine learning.** Each fault has a clear, explainable signature; rules give an answer
  *and* the evidence for it, run in seconds, and can't hallucinate.
- **Compare against intent, not against "normal".** The diagnoser doesn't need a baseline of healthy
  behaviour; the YAML *is* the baseline.
- **Measured probes for faults that configs can't show.** This costs most of the 5 seconds, but it is the
  only honest way to localise latency and loss.

## Limits (read before quoting the number)

- **The rules were written knowing the 12 fault types.** 60/60 shows that every rule works on its
  intended fault, under randomised targets and real protocol behaviour. It does **not** show that the
  diagnoser would find a fault it has no rule for: then it answers `unknown`, listing the symptoms.
- **Seed overlap:** the dev run and the first 12 test incidents used the same seeds (1000–1011), so the
  same 12 fault and target pairs, captured at different times. For the deterministic rules this matters
  little, but it matters for the LLM ([chapter 13](13-llm-triage.md)), so I report it here too.
- One fault at a time. Real outages sometimes stack.

## What went wrong

- **Recovery, not diagnosis, was the hard part.** 6 of 72 incidents needed a redeploy after revert.
  ([log entry 12](troubleshooting-log.md#12-some-reverts-did-not-recover-in-time))
- **Saved probe results could be read back under the wrong link name,** because the order of the shared
  segments came from a Python set. The live diagnoser was unaffected (it collects and reads in the same
  process), but the LLM evidence was not. Found by the replay test.
  ([log entry 17](troubleshooting-log.md#17-a-python-sets-order-mislabelled-a-link-probe))
- I briefly had two different files called `evaluate.py` (diagnoser and LLM). I renamed the LLM one to
  `triage/score.py` to keep commands unambiguous.

## Lessons

- Define "correct" before you score, write it into the code, and don't change it after seeing results.
- The most valuable output isn't the label; it's the evidence line that lets a human verify it in five
  seconds.
- Keep the raw evidence. Saving every bundle is what made an offline test, and the bug it found, possible.
