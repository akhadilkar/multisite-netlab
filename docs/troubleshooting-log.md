# Troubleshooting log

Every real problem hit while building this lab, in the order it happened. Each entry follows the same
structure: **symptom → evidence → root cause → fix → lesson**. The method throughout was bottom-up:
configuration file → generated output → running process → logs → packets.

---

## 1. Only one kernel module loaded

- **Symptom:** after `modprobe mpls_router mpls_iptunnel`, `lsmod` listed `mpls_router` but not
  `mpls_iptunnel`.
- **Root cause:** without `-a`, `modprobe` loads only the first module named and treats the remaining
  words as parameters for it.
- **Fix:** `modprobe -a mpls_router mpls_iptunnel`, plus a file in `/etc/modules-load.d/` so both load
  at boot.
- **Lesson:** verify the result of every prerequisite step, not just that the command returned.

## 2. OSPF looked broken — checked before the Wait timer

- **Symptom:** neighbor stuck at `2-Way/DROther`, no OSPF route, ping failed.
- **Evidence:** the neighbor's uptime was 5.3 seconds.
- **Root cause:** on broadcast links OSPF waits the full dead interval (40 s) before electing a DR;
  until then neighbors don't exchange routes. Nothing was wrong.
- **Fix:** none needed; re-checked after 40 s → `Full/DR`, route present, ping OK.
- **Lesson:** automated validation must wait for convergence (adjacencies Full) before judging
  reachability.

## 3. vtysh.conf warnings

- **Symptom:** every `vtysh` command printed "Can't open configuration file /etc/frr/vtysh.conf" and
  "processing failure: 11".
- **Root cause:** a small optional file was missing from the container.
- **Fix:** mount a one-line `vtysh.conf` (`service integrated-vtysh-config`) into each router.

## 4. A false positive: DNS returned management addresses

- **Symptom:** `h2.site-a.lab` resolved to `172.20.20.2`, and an h3 → h1 ping succeeded.
- **Evidence:** the ping arrived with **`ttl=64`** — zero router hops on a path that should cross four.
- **Root cause:** dnsmasq also read the container's `/etc/hosts`, where containerlab lists nodes with
  their **management** addresses. Those entries overrode DHCP-registered names, and the ping travelled
  over containerlab's management side-channel.
- **Fix:** `no-hosts` in the dnsmasq template. After: `h2.site-a.lab → 10.1.20.146`.
- **Lesson:** "ping succeeds" is not proof of correct routing. Check TTL or traceroute.

## 5. ospfd crash loop on a-core2 (FRR 10.7.1)

- **Symptom:** area 2 could not reach area 1; traceroute died after the first hop.
- **Evidence, bottom-up:**
  1. a-core1 saw only 2 of 3 expected OSPF neighbors — a-core2 was missing.
  2. a-acc2 had no OSPF route to `10.1.20.10`, only the management default route via `eth0`.
  3. On a-core2: `ospfd is not running`; ping to a-core1 worked; bridge ports were `forwarding`.
  4. Logs: `ospfd state -> up` followed ~5 s later by `ospfd state -> down : read returned EOF`,
     restarted by watchfrr with exponential backoff (5 s → 1 → 2 → 4 → 8 → 10 min).
  5. Crash logs: `Received signal 11 (si_addr 0x0)` — a null-pointer dereference — in
     `ospf_spf_calculate_schedule_worker` and `ospf_abr_task_timer`.
  6. `diff` of the two ABR configs showed only the expected per-router values.
- **Root cause (at the time):** a software bug in FRR's OSPF code, not a configuration error.
- **Fix (at the time):** pinned FRR **10.6.2**; all ospfd processes stable, full reachability.
- **Follow-up:** this conclusion turned out to be premature — see entry 9.
- **Side lesson:** the management default route turned a clear failure into a confusing one (traffic
  leaked out the side door and vanished). It was removed from all routers in the next stage.

## 6. (Design decision) Removing the management default route

- **Problem:** containerlab gives every container a default route via its management network. Routers
  with a missing route silently sent traffic there instead of failing.
- **Change:** the generator runs `ip route del default` on every router and host at start.
- **Effect:** later failures produced explicit errors naming the router at fault, e.g.
  `From 10.1.10.1 … Destination Net Unreachable`.

## 7. BFD not running — patch regex did not match

- **Symptom:** `bfdd is not running`; the generated config had `bfdd=no` and no `neighbor … bfd` lines.
- **Evidence:** `grep -c "bfd: true" topology/netlab.yml` returned `0`, while the template and
  generator patches were present.
- **Root cause:** the patch's regular expression used `\w+` to match route-map names, but `\w` does not
  match hyphens, so names like `GRE-IN` never matched and the patch made no changes.
- **Fix:** `[\w-]+`; the patch then reported 4 sessions updated, and the generated files showed
  `bfdd=yes` and both `neighbor … bfd` lines.
- **Lesson:** a patch script should assert the number of changes it made — this one did, which is why
  the failure was detectable.

## 8. The one-sided tunnel failure

- **Symptom:** with the backbone down and `gre1` downed on a-edge only, pings to Site B failed even
  though the IP-in-IP backup was up.
- **Evidence:** a capture on the ISP's link to b-edge showed requests arriving as **IP-in-IP**, replies
  leaving as **GRE** — and b-edge still sending **BGP keepalives into the GRE tunnel**. b-edge's routing
  table still listed GRE (localpref 50) as best.
- **Root cause:** a GRE tunnel has no carrier signal; its state is `UNKNOWN`. a-edge knew its side was
  down; b-edge would only learn when its BGP hold timer (180 s) expired. Meanwhile, routing was
  **asymmetric into a black hole**.
- **Fix:** BFD on all four tunnel BGP sessions. After: b-edge marked the GRE BFD peer `down` within
  seconds, switched to IP-in-IP, and BFD itself was visible inside the IP-in-IP tunnel.
- **Lesson:** logical paths (tunnels, links through switches) can fail on one side only. Fast,
  bidirectional liveness detection is essential.

## 9. Intermittent ospfd crash on ABRs — measured and isolated

- **Symptom:** during the BFD retest, h1 got `Destination Net Unreachable` from a-acc1.
- **Evidence:** ospfd **down on a-core1** (FRR 10.6.2 this time). Crash logs: the same null-pointer
  dereference in `ospf_abr_task_timer` / `ospf_spf_calculate_schedule_worker` as entry 5. The first crash
  came 5 s after start; every restart crashed again (6 crashes).
- **Insight:** the bug was not version-specific — it was **intermittent**, and one clean run on 10.6.2
  had been mistaken for a fix. Every crash hit an ABR, in the code that builds area summaries.
- **Experiment:** a script (`tools/ospf-stability.sh`) redeploys the lab N times and counts crash reports
  on every OSPF router. Two variants, identical except for `area … range`:

  | Variant | Runs with an ospfd crash |
  |---|---|
  | With area-range summarization | **2 of 15** (both on a-core2) |
  | Without it | **0 of 15** |

  A first 4-run trial showed 0/4 for both — too small a sample, which motivated the 15-run test.
- **Interpretation:** the sample is small, but the result agrees with all other evidence (ABR only,
  summary-building code, two FRR versions, only with summarization configured).
- **Fix:** removed `area … range` from the ABRs. Verified: all 7 OSPF routers running, inter-area routes
  present individually, Site A ↔ Site B and Site A → internet working.
- **Lessons:**
  - One passing run does not prove an intermittent bug is fixed. Measure a failure rate.
  - Change one variable at a time.
  - Part 6's validation will check every routing daemon after each deploy and redeploy if one crashed,
    so fault-injection experiments are never contaminated by crashes that weren't injected.

## 10. The validator blamed the MTU for packet loss

- **Symptom:** in my first blind test (a lossy link), the validator reported an MTU problem on a path.
- **Evidence:** the 1500-byte "don't fragment" ping had simply lost its packets; there was no
  "message too long, mtu=…" line in ping's output at all.
- **Root cause:** the check treated "no reply to the big ping" as "too big for the path".
- **Fix:** report "too big for the path (path MTU N)" only when ping reports a smaller MTU; otherwise
  "no reply at all (loss or outage, not proven to be MTU)".
- **Lesson:** a failed test only proves its specific cause if nothing else could produce the same result.

## 11. A stale MPLS label route that every control-plane check missed

- **Symptom:** after reverting an `ldp-disabled` fault, all IS-IS, LDP and BGP checks passed, yet traffic
  from p3 to p1's loopback looped inside the backbone. A few minutes later, sessions began to drop as their
  hold timers expired.
- **Evidence:** on p2, label 16 had two next hops, p1 *and* p3 (a leftover equal-cost entry), so some
  packets for p1 were sent back towards p3.
- **Root cause:** a stale LDP/MPLS forwarding entry left behind after the revert. It happened
  intermittently, and a manual reproduction did not trigger it, so the exact trigger is unknown.
- **Fix:** a new validator category, `core`: every LDP router pings every other LDP router's loopback from
  its own loopback. A stale label path now fails validation instead of hiding behind healthy sessions.
- **Lesson:** healthy control plane ≠ working data plane. Test the forwarding path itself.

## 12. Some reverts did not recover in time

- **Symptom:** in 6 of 72 evaluation incidents, the network did not validate clean within 150 s of the
  revert, and the harness redeployed.
- **Evidence:** the p3 `CUST-B` filter fault in every run (3 of 3), two `bgp-wrong-remote-as` faults and
  one `ldp-disabled` fault. 5 of these 6 were in the 60 test incidents.
- **Hypothesis tested:** a back-off timer in the routing daemons delaying recovery. Disproved: a manual
  revert of the same fault recovered in 19 s.
- **Status:** open. Recovery is handled (redeploy), and diagnosis results are unaffected, because recovery
  happens after scoring.
- **Lesson:** write down disproved hypotheses too; they stop you from re-testing the same idea later.

## 13. A p95 of 240 ms for a 100 ms delay

- **Symptom:** during a 100 ms latency fault, Grafana's p95 RTT showed about 243 ms.
- **Evidence:** the exact mean (sum ÷ count of the same histogram) was 103 ms.
- **Root cause:** the probe's histogram has buckets at 100 ms and 250 ms. Every RTT (just above 100 ms) fell
  into the 100–250 ms bucket, and `histogram_quantile` assumes values are spread evenly inside a
  bucket, so the 95th percentile lands near its top.
- **Fix:** a mean line next to p95, with the panel titled "mean (exact) and p95 (bucket estimate)".
- **Lesson:** a percentile from a histogram is an estimate whose error depends on the bucket edges.

## 14. More loss on the dashboard than was injected

- **Symptom:** 40% loss injected on p2:eth1; probe loss peaked at 63–70%.
- **Evidence:** at the same time, the validator showed IS-IS, LDP and `core` failures, not just path
  failures.
- **Root cause:** the lossy link also carried routing-protocol traffic. Lost hellos and keepalives made
  adjacencies flap, causing short full outages on top of the random 40%.
- **Lesson:** data-plane faults spill into the control plane, which also spreads their symptoms far from
  the faulty link (and makes them harder to diagnose).

## 15. Slow LLM calls, rate limits and daily quotas

- **Symptom:** the first local model call seemed to hang; later, some Gemini answers took about 180 s.
- **Evidence:** the local call was loading an 8B model and reading 8.7k tokens on a laptop (78–146 s per
  answer). The 180 s Gemini calls were retry waits after "overloaded" errors; the answers themselves took
  11–33 s. One model allows only 20 requests per day.
- **Further evidence:** the AI Studio usage page showed 16 of 20 daily requests used for only 6 recorded
  answers: failed attempts count against the limit too.
- **Fix:** a progress line before every call; at most 3 attempts per question, with each wait printed; on any failure the scorer stops
  **without recording an answer** (so a quota error never counts as a wrong diagnosis) and prints the
  `--resume` command for the next day.
- **Later:** the full local run slowed from about 150 s to about 290 s per answer as the fanless laptop
  heated up, and the 21st answer passed the 10-minute limit. I stopped there and reported 20 of 60.
- **Lesson:** separate "the model was wrong" from "the API failed" in the data, or the accuracy number
  quietly mixes the two.

## 16. The dev set and the test set shared seeds

- **Symptom:** found while writing these docs: the dev run (seeds 1000–1011) and the first test batch
  (seeds 1000–1023) began with the same seeds.
- **Evidence:** the 12 dev incidents have exactly the same fault and target as the first 12 test
  incidents; counting repeats, 15 of the 60 test incidents match a dev incident.
- **Impact:** for the diagnoser, little (deterministic rules). For the LLM: Gemini 3.5 Flash Lite scored
  10/15 on the overlapping incidents and 31/45 on the rest, so no sign of inflation.
- **Fix for the future:** separate seed ranges per set, recorded next to each result.
- **Lesson:** "independent test set" has to be checked, not assumed.

## 17. A Python set's order mislabelled a link probe

- **Symptom:** the first run of the new offline replay test reproduced 71 of 72 saved diagnoses. On the
  72nd (`20261201-080904-link-loss`), the replay blamed `a-edge:eth1<->a-core1:eth1`, while the live run
  had correctly blamed `a-acc1:eth2<->dns-a:eth1`. Repeated runs did not always agree.
- **Evidence:** the saved output stored as "probe 13" begins `PING 10.1.20.10` (dns-a), but in the replaying
  process probe 13 was the pair aimed at `10.0.0.2` (a-core1). With `PYTHONHASHSEED` fixed, some seeds
  reproduced 72/72 and others 71/72.
- **Root cause:** the topology model kept the shared segments (`br-a0`, `br-a1`) in a Python `set`. A
  set's iteration order for strings changes from process to process (hash randomisation), so the
  numbering of the link probes did too. Collecting and reading in one process (the live diagnoser) was
  always consistent; reading a saved bundle in a *new* process (the replay, and the LLM evidence builder)
  could attach each probe result to the wrong link.
- **Impact:** checked by script across all 72 bundles: only this incident had a faulty probe at an
  affected position. The live diagnoser's 60/60 is unaffected. Gemini 4 Hydrogen was shown the mislabelled
  line, quoted it, and answered a-core1: its only miss. Re-asked with corrected evidence, it answered
  correctly; Flash Lite was still wrong.
- **Fix:** keep the segments in YAML order (a list), and realign old bundles by the `PING <address>` line
  at the start of each probe's output. Regression tests check that the order is identical across
  processes and that a scrambled bundle is realigned.
- **Lesson:** anything saved by position needs a stable order. Never rely on the order of a `set`, and
  store a key (here, the target address) next to the value when you can.

