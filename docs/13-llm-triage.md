# 13 · LLM triage: can a language model find the fault from raw evidence, and can I check its answer?

## Goal

Language models are increasingly pitched as on-call assistants. I wanted to test that claim on my own
network, honestly: give a model **only** the evidence a human would have (design intent, failing
checks, raw command output), never the answer, and measure two things against the injector's ground
truth:
1. **Accuracy:** does it name the right fault in the right place?
2. **Grounding:** are the lines it quotes as evidence actually in the evidence, or invented?

## Concepts

### What a large language model (LLM) does here
It reads a long text (the prompt) and writes a continuation, one token (word piece) at a time. It has
no access to the lab; it only knows what is in the prompt. The prompt here is about 8,700 tokens:
the network's design plus every router's state.

### Hallucination and grounding
A model can produce fluent, confident text that is false (**hallucination**). The defence used here is
**grounding**: the model must quote the evidence lines it relied on, and a script checks that each
quote appears word for word in what it was given. A quote that isn't there is visible, not hidden.

### Structured output and temperature
The model must reply with one JSON object, `{"fault", "location", "evidence": [...], "explanation"}`,
so answers can be scored by a program. **Temperature 0** makes it pick the most likely token each time,
reducing run-to-run variation.

### Local vs hosted models
- **Local** (Ollama, `qwen3:8b`, on the Mac): free, private, no limits, but slow on a laptop for an
  8.7k-token prompt.
- **Hosted** (Google's Gemini API, free tier): fast and much stronger, but with daily request limits
  and occasional "overloaded" errors.

### Dev set vs test set (again)
Prompt changes must be judged on a **dev** set; the reported number comes from a **test** set the prompt
was never adjusted for. Changing the prompt after seeing test errors and re-running the same test is
overfitting, even if the changes feel general.

**To go deeper:** Google's [Gemini API docs](https://ai.google.dev/gemini-api/docs) ("OpenAI
compatibility" page); [Ollama API docs](https://github.com/ollama/ollama/blob/main/docs/api.md);
search *"LLM hallucination grounding"*, *"chain-of-thought prompting"* (why reasoning before the
answer helps); Andrej Karpathy's *"Intro to Large Language Models"* talk on YouTube.
**Practice:** run `python3 triage/triage.py --bundle <an evidence file> --show-prompt` and try to find
the fault yourself from the same text the model reads.

## How it works

```mermaid
flowchart LR
    b["evidence bundle<br/>(saved by the diagnoser)"] --> ev["evidence text, ~8.7k tokens:<br/>1. failing checks (start here)<br/>2. design intent YAML<br/>3. per router: OSPF, IS-IS, LDP, BFD,<br/>BGP summary, interfaces, running-config<br/>4. link probe results"]
    ev --> llm["LLM<br/>(Gemini API or local Ollama)"]
    llm --> ans["JSON: fault, location,<br/>quoted evidence, explanation"]
    ans --> g["grounding check:<br/>is every quote in the evidence?"]
    ans --> s["score vs ground truth<br/>(same rules as the diagnoser)"]
```

- `triage/triage.py` builds the evidence text and asks the model, either **live** (collect from the
  running lab now) or from a **saved bundle**. It never sees the diagnoser's conclusion or the
  injector's log.
- The system prompt: use only the evidence; compare devices with the design intent; method:
  1) read the failing checks, 2) note the routers and links involved, 3) compare their output and config
  with the intent, 4) choose the single deviation that explains all symptoms; quote lines exactly.
- `triage/score.py` runs the model over **the same 60 incidents** the diagnoser was scored on, with the
  same location rules, and writes `answers.jsonl` and `summary.md`. It stops cleanly when an API limit is
  hit (so a quota error is never scored as a wrong answer) and can `--resume` the next day.

## Results

| Model | Incidents | Type + location | Type only | Quotes found verbatim | Median time |
|---|---|---|---|---|---|
| Rule-based diagnoser ([ch. 11](11-diagnoser.md)) | 60 test | **60/60** | 60/60 | n/a | 5.2 s |
| **Gemini 4 Hydrogen** | 60 test | **59/60 (98%)** | 60/60 | 268/268 (100%) | 6.4 s† |
| Gemini 3.5 Flash Lite | 60 test | **41/60 (68%)** | 49/60 (82%) | 230/243 (95%) | 1.1 s |
| Gemini 3 Flash | 12 dev | 12/12 | 12/12 | 53/53 | 11–33 s* |
| qwen3:8b (local), first prompt | 3 | 0/3 | 0/3 | 10/12 | 78–146 s |
| qwen3:8b (local, on the Mac) | first 20 of 60 test‡ | 3/20 (15%) | 3/20 | 139/181 (77%) | 226 s |

\* 4 of the 12 answers took 11–33 s; the other 8 took 174–203 s because the free-tier preview model
returned "overloaded" errors and my code waited and retried.
† The first 6 Hydrogen answers ran on the free tier, with "overloaded" retries inside the times; the other
54 ran on a paid key and cost **$2.10** in total (about 4 cents per incident).
‡ I stopped the local run after 20 incidents (all 12 fault types included): answers took 2.5–5 minutes
each and grew slower as the fanless laptop heated up, the 21st passed my 10-minute limit, and the
result was already clear. All 20 of its answers named an OSPF fault (18 an area or hello mismatch),
whatever the actual fault was. I report the 20 as they are rather than finishing or dropping the run.

By fault type (5 incidents each; type and location correct):

| Fault | Hydrogen | Flash Lite | Diagnoser |
|---|---|---|---|
| bgp-filter-block | 5/5 | 4/5 | 5/5 |
| bgp-wrong-remote-as | 5/5 | 5/5 | 5/5 |
| ldp-disabled | 5/5 | 4/5 | 5/5 |
| link-down | 5/5 | 0/5 | 5/5 |
| link-latency | 5/5 | 4/5 | 5/5 |
| link-loss | 4/5 | 3/5 | 5/5 |
| ospf-area-mismatch | 5/5 | 5/5 | 5/5 |
| ospf-auth-mismatch | 5/5 | 4/5 | 5/5 |
| ospf-duplicate-router-id | 5/5 | 2/5 | 5/5 |
| ospf-hello-mismatch | 5/5 | 5/5 | 5/5 |
| ospf-mtu-mismatch | 5/5 | 5/5 | 5/5 |
| ospf-network-type-mismatch | 5/5 | 0/5 | 5/5 |

**The headline:** with the same prompt and the same evidence, the stronger model got 59 of 60 right
and quoted the evidence word for word every time. The smaller model's misses were therefore mostly
the model's limits, not missing evidence.

**Hydrogen's one miss was my bug, not the model's.** In that incident (40% loss on a-acc1's link to the
DNS server), the evidence text it received labelled the lossy probe as `a-edge:eth1 -> a-core1:eth1`, and
it answered a-core1, quoting that line. The probe results had been read back under the wrong link names
([log entry 17](troubleshooting-log.md#17-a-python-sets-order-mislabelled-a-link-probe)). After the fix I
asked both models about that one incident again:

| Model | Answer with corrected evidence | Quotes verified |
|---|---|---|
| Gemini 4 Hydrogen | link-loss @ a-acc1:eth2: **correct** | 5/5 |
| Gemini 3.5 Flash Lite | ldp-disabled @ p1:eth3: still wrong (the LDP red herring below) | 2/2 |

The tables above keep the numbers as originally measured. On correct evidence Hydrogen would be 60/60, but
that is one re-asked incident, not a fresh run, so I report it as a note rather than as the result. No other
incident had a faulty probe affected by the bug (checked by script).

The incidents were captured on 24 November and 1 December 2026, after Gemini 4 Hydrogen's release
(12 November), from my own private lab, so the model can't have seen them before.

## What Flash Lite's misses say (error analysis of the 19)

I read every wrong answer's explanation and checked my own claims against the raw evidence.

| Pattern | Misses | What happened |
|---|---|---|
| Right link, wrong end | 7 | All 5 link-down misses named the far end of the correct link, plus one auth and one network-type miss. The evidence does distinguish the ends: the shut interface lacks the `UP` flag, the far end shows `NO-CARRIER,…,UP`, and the prompt asked for the end "that is administratively down". |
| Right explanation, wrong label | 5 | e.g. the explanation says "a-acc1 shares router ID 10.255.0.2 with a-core1" but the label says `ospf-area-mismatch`. My JSON format asks for `fault` **before** `explanation`, so the model commits to a label before it has reasoned. |
| LDP red herring | 4 | Answered "LDP missing on a-edge:eth3 / p1:eth3". My YAML says `ldp: true` for the whole router; LDP actually runs only on IS-IS interfaces, a rule that lives in the generator's code, not in the YAML. The diagnoser knows the rule; the model can't. |
| Wrong interface on the right router | 1 | LDP missing on p1:eth1, answered p1:eth2. |
| Other wrong diagnoses | 2 | a loss fault blamed on BGP, a duplicate router ID called an area mismatch. |

**The 13 quotes not found word for word:** 4 were real lines with the router name added in front,
3 reformatted true facts (flattened YAML, merged config lines), 2 were sentences instead of quotes, and
**4 stated something false** (for example, that the design file sets hello 5, or the wrong neighbor).
So about 4 of 243 quotes (under 2%) misstate a fact; the grounding check catches all 13.

**Scoring stays strict.** Counting "right link, wrong end" as correct would give 46/60, but that rule
would be chosen after seeing the results, and the evidence does show which end was shut.

**Dev/test overlap, disclosed.** The dev run and the first test batch used the same seeds (1000–1011),
so 15 of the 60 test incidents share their fault and target with a dev incident (fresh captures, same
fault). The first prompt revision was also prompted by the 0/3 qwen3 run on 3 of those incidents.
Flash Lite scored 10/15 (67%) on the overlapping incidents and 31/45 (69%) on the rest; Hydrogen scored
15/15 and 44/45. There is no sign the overlap inflated either result.

## Design decisions and trade-offs

- **Evidence only, never the diagnoser's answer.** Otherwise I'd be measuring whether the model can copy.
- **Mandatory quotes plus an automatic grounding check.** An answer a human can verify in seconds is worth
  more than a fluent one.
- **Symptoms first, then the method in the prompt.** Long prompts bury the signal; putting the failing
  checks first ("start here") and spelling out a method was the main prompt change, made after the first local model scored 0/3
  and before the 60-incident runs.
- **Two providers behind one function** (Ollama's API and Gemini's OpenAI-compatible endpoint), so models
  can be swapped with a flag and compared on identical input.
- **No prompt changes after the test run.** The two obvious fixes (ask for the explanation before the
  label; make LDP-per-interface explicit in the YAML) would be a version 2, checked on a dev set and
  reported **next to** version 1, never instead of it.

## What went wrong

1. **The first local call looked frozen**, and I interrupted it. It was just slow: loading an 8B model and
   reading 8.7k tokens on a laptop takes minutes. I added a progress line before every call.
   ([log entry 15](troubleshooting-log.md#15-slow-llm-calls-rate-limits-and-daily-quotas))
2. **"Slow" Gemini answers were really retries** after "overloaded" errors, and one model allows only 20
   requests a day, with failed attempts counting against it. My code now retries at most twice with long,
   printed waits; `score.py` stops without recording on failure and resumes later.
3. **The dev/test seed overlap** described above: a mistake in how I set up the runs, caught when I wrote
   these docs. ([log entry 16](troubleshooting-log.md#16-the-dev-set-and-the-test-set-shared-seeds))
4. **A bug in my evidence builder mislabelled one probe,** costing Hydrogen its only miss. Found by the
   offline replay test. ([log entry 17](troubleshooting-log.md#17-a-python-sets-order-mislabelled-a-link-probe))

## Lessons

- **The model made the difference.** With identical evidence and prompt, a strong model nearly matched the rules
  (59/60 in about 6 s vs 60/60 in 5 s, and its one miss came from my bug), with every quote verified; a small hosted model reached 68%, and
  an 8B model on my laptop 15% at about 4 minutes per answer. Running locally keeps data private, but for
  an 8,700-token prompt like this it needs far more than a laptop-sized model. The
  weaknesses I found in my prompt and YAML (label before reasoning, the implicit LDP rule) hurt the small
  model; the strong model got past them, so they are still worth fixing.
- **Rules are still the right first line** for known fault types: free, deterministic, explainable. An LLM
  is most useful where no rule exists yet, and only with a grounding check.
- **Order matters in structured output:** ask for the reasoning before the conclusion.
- **Implicit rules in code are invisible to anyone reading the data,** human or model. If the intent
  file doesn't say it, it isn't part of the intent.
- **Error analysis is where the learning is.** The 68% alone says little; the patterns in the 19 misses
  point to fixes in my own prompt and YAML.
- **Finishing a measurement can be worth a few dollars.** The free tier's 20 requests a day (with failed
  retries counting against it) would have stretched one run over a week; a $5 prepaid credit with
  auto-reload off finished it in about 10 minutes for $2.10, with a hard spending cap.
