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
