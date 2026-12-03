# 10 · Fault injection: breaking the network on purpose, with a record of exactly what broke

## Goal

To measure a diagnoser honestly I need incidents where the **right answer is known**. Real outages
don't come with an answer key, so I built a tool that breaks the lab in 12 realistic ways, picks the
target at random, and writes down exactly what it did. That log is the ground truth; the diagnoser and
the LLM assistant never read it.

## Concepts

### Chaos engineering
Deliberately injecting failures to learn how a system behaves before a real outage teaches you the hard
way. Netflix's *Chaos Monkey* is the well-known example. Here it serves a second purpose: generating
labelled test data.

### Ground truth and blind testing
**Ground truth** is the known correct answer. In a **blind** test the person or program being tested
can't see it: `--blind` hides the injected fault from the screen and from the monitoring dashboard
until it is revealed.

### The 12 faults and why each breaks things

| Fault | What the injector does | Why it breaks the network |
|---|---|---|
| ospf-area-mismatch | moves one side of an adjacency into area 99 | OSPF neighbors must agree on the area; hellos from another area are discarded |
| ospf-hello-mismatch | hello 5 s / dead 20 s on one side (neighbors use 10/40) | mismatched timers: hellos are discarded |
| ospf-mtu-mismatch | interface MTU 1400 on one side | during database exchange OSPF rejects a neighbor's larger MTU: stuck in `ExStart` |
| ospf-duplicate-router-id | a router takes another router's router ID | OSPF identifies routers by ID; two with the same ID corrupt the map |
| ospf-network-type-mismatch | one side of a point-to-point link switched to broadcast | the two sides describe the link differently, so the path is discarded |
| ospf-auth-mismatch | MD5 authentication on one side only | unauthenticated hellos are rejected |
| bgp-filter-block | an inbound prefix-list entry denies a route that should be accepted | session stays up, route silently missing (the subtle one) |
| bgp-wrong-remote-as | an eBGP neighbor's AS set to 64512 | the peer's OPEN message carries a different AS: session refused |
| link-down | `ip link set down` on one interface | nothing crosses the link |
| link-latency | `tc netem delay 100ms` | everything works, slowly |
| link-loss | `tc netem loss 40%` | everything works, unreliably, and protocols start to flap |
| ldp-disabled | LDP removed from one backbone interface | no labels exchanged with that neighbor: customer traffic loses its MPLS path |

**To go deeper:** *"Principles of Chaos Engineering"* (principlesofchaos.org);
[`tc-netem` man page](https://man7.org/linux/man-pages/man8/tc-netem.8.html); RFC 2328 section 10
(OSPF neighbor state machine, which explains most of the OSPF faults); video search
*"OSPF neighbor stuck in ExStart"*.
**Practice:** on a Linux VM, `sudo tc qdisc add dev eth0 root netem delay 100ms`, ping something,
then `sudo tc qdisc del dev eth0 root`.

## How it works

```mermaid
flowchart LR
    yaml["topology/netlab.yml"] --> targets["every valid target<br/>for each fault type<br/>(163 in total)"]
    targets --> pick["pick one<br/>(seeded random)"]
    pick --> do["apply via docker exec:<br/>vtysh, ip, tc"]
    do --> log[("faults/log.jsonl<br/>ground truth")]
    do --> state[("faults/active.json<br/>undo steps")]
    state --> revert["revert"]
```

- **Targets come from the YAML,** like the validator's checks: an OSPF fault can only target an
  interface that should have an OSPF adjacency; `bgp-wrong-remote-as` only targets eBGP neighbors;
  latency and loss skip idle backup links (where they would change nothing measurable).
- **Seeded randomness:** `--seed 1003` always picks the same target, so a run can be repeated exactly.
- **One fault at a time.** The undo steps are saved when the fault is injected, so `revert` never has to
  guess.
- Commands: `list`, `targets FAULT`, `inject FAULT [--target …]`, `random`, `status [--reveal]`,
  `revert`.

| Fault | Targets | Fault | Targets |
|---|---|---|---|
| ospf-area-mismatch | 9 | bgp-filter-block | 6 |
| ospf-hello-mismatch | 9 | bgp-wrong-remote-as | 12 |
| ospf-mtu-mismatch | 9 | link-down | 27 |
| ospf-duplicate-router-id | 22 | link-latency | 25 |
| ospf-network-type-mismatch | 6 | link-loss | 25 |
| ospf-auth-mismatch | 9 | ldp-disabled | 4 |

## Design decisions and trade-offs

- **Realistic faults over dramatic ones.** "Kill the router" is easy to detect. A deny entry in a
  prefix-list leaves every session `Established` and every daemon running, and still breaks inter-site
  traffic. That is the kind of fault people actually spend hours on.
- **Each fault is one small, reversible change** applied with the same tools an engineer would use
  (`vtysh`, `ip`, `tc`). Some need a nudge to take effect immediately (`clear ip ospf interface`,
  `clear bgp … soft in`), as they would on a real router.
- **The injector records what it did; it doesn't decide whether the network broke.** Whether a fault
  had visible symptoms is the validator's job.
- **Trade-off:** the 12 types are the ones I chose, and the diagnoser was written knowing them. That is
  a limitation of the evaluation, discussed in [chapter 11](11-diagnoser.md).

## Verification

`tools/fault-smoke.sh` injects every fault type once, checks that the validator notices it, reverts,
and checks that the network recovers. Result: **12/12 detected and recovered.**

A latency fault and a loss fault are visible on the dashboard in
[chapter 12](12-monitoring.md) (the injected fault is shown only when the test is not blind).

## What went wrong

- **Reverting did not always heal the network within 150 s** (6 of 72 incidents across all runs),
  mostly BGP faults, most of them on p3. The evaluation redeploys in that case. The cause is still open.
  ([log entry 12](troubleshooting-log.md#12-some-reverts-did-not-recover-in-time))
- **A revert left a stale MPLS route** that every control-plane check missed.
  ([log entry 11](troubleshooting-log.md#11-a-stale-mpls-label-route-that-every-control-plane-check-missed))

## Lessons

- "Revert" is not the same as "recovered". Always confirm with the validator.
- Loss is not a clean fault: 40% loss on a backbone link also makes IS-IS, LDP and BGP flap, so its
  symptoms spread far beyond that one link.
