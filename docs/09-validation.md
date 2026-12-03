# 09 · Automated validation: is the network what the YAML says it is?

## Goal

After every deployment, answer one question automatically, in seconds: **does the running network
match the design?** Not "do the routers respond", but "is every adjacency up, is every expected route
present and learned from the right protocol, does traffic take the intended path, and does DNS work".
Everything later (fault injection, diagnosis, monitoring, the LLM assistant) depends on this check
being trustworthy.

## Concepts

### Intent-based validation
The YAML file already describes what the network **is**: routers, links, areas, BGP neighbors. From it,
the validator can *derive* most of what must be true: two routers on a point-to-point OSPF link must be
`Full` neighbors, every LDP router must have a session with its IS-IS neighbors, and so on. A second,
small file, `validate/expectations.yml`, adds what the network should **do** that the topology alone
can't express: "a-edge must *not* have a route to `10.1.0.0/16`", "h1 → hb1 must cross 8 routers".

### Control plane vs data plane
- **Control plane:** the routers' conversations — OSPF neighbors, BGP sessions, LDP labels.
- **Data plane:** whether real packets actually get through.
A healthy control plane does not guarantee a working data plane (entry 11 in the
[troubleshooting log](troubleshooting-log.md) is exactly that case), so I check both.

### TTL as a path fingerprint
Every router decrements a packet's TTL by one. Linux starts at 64, so a reply arriving with `ttl=56`
crossed 8 routers. If the expected TTL changes, traffic took a **different path**, even though the
ping succeeded. This came straight out of an early false positive
([log entry 4](troubleshooting-log.md#4-a-false-positive-dns-returned-management-addresses)).

### Path MTU with "don't fragment"
`ping -M do -s 1472` sends a 1500-byte packet that routers may not split. If a link on the path has a
smaller MTU, the packet is dropped and (usually) the router reports the smaller size. This catches
tunnel and MTU mistakes that small pings miss.

**To go deeper:** Cisco's and Juniper's material on *"intent-based networking"*; Google's SRE book,
chapter 6 *"Monitoring Distributed Systems"* (free online); `man ping` (the `-M` option);
video search *"traceroute TTL explained"*.
**Practice:** on any Linux machine, `ping -c1 8.8.8.8` and work out how many hops away it is from the
`ttl=` value.

## How it works

```mermaid
flowchart LR
    yaml["topology/netlab.yml<br/>(what the network IS)"] --> derive["derive expected<br/>adjacencies, sessions"]
    exp["validate/expectations.yml<br/>(what it should DO)"] --> checks
    derive --> checks["136 checks<br/>in 11 categories"]
    collect["collect: show commands, ip, ping, dig<br/>on every node, in parallel"] --> checks
    checks --> verdict{"exit code"}
    verdict -->|0| ok["NETWORK OK"]
    verdict -->|1| deg["DEGRADED: list of failing checks"]
    verdict -->|2| crash["a routing daemon crashed:<br/>redeploy"]
```

Two phases; the collect phase runs in parallel across every node with `docker exec`:
1. **Collect** — read-only commands only: `vtysh` show commands, `ip -j addr` (JSON), process
   checks, pings, `dig`.
2. **Evaluate** — pure Python comparing that output with the YAML. No network access in this phase, so
   the same functions can later be reused by the diagnoser, the exporter and the LLM evidence builder.

| Category | Examples of what is checked |
|---|---|
| daemons | the routing daemons the YAML implies are running; no crash logs |
| links | every cabled interface up; MTU equal at both ends of a link and across a segment |
| ospf | every expected adjacency `Full`; the intended DR on the shared segment |
| isis / ldp | every backbone adjacency `Up`; every LDP session `OPERATIONAL` |
| core | every LDP router's loopback reaches every other one (data plane through the labels) |
| bgp / bfd | every session `Established`; every BFD peer `up` |
| routes | default routes from the right protocol; inter-site routes via the backbone and MPLS-encapsulated; p2 has *no* route to either site; filtered prefixes absent |
| paths | 6 host-to-host paths: reachable, expected TTL, no loss, RTT under 20 ms, 1500-byte packets with DF set |
| dns | a DHCP-registered name and a cross-area name resolve correctly |

`./deploy.sh` runs the validator after every deployment with `--wait 180`: if checks fail, it retries
every 5 s until they pass or time runs out, because protocols need time to converge
([log entry 2](troubleshooting-log.md#2-ospf-looked-broken--checked-before-the-wait-timer)).
If a routing daemon crashed, it exits with code 2 and `deploy.sh` redeploys (up to 3 times), so later
experiments never run on a network that was already broken
([log entry 9](troubleshooting-log.md#9-intermittent-ospfd-crash-on-abrs--measured-and-isolated)).

## Design decisions and trade-offs

- **Derive checks from the YAML instead of listing them by hand.** Adding a router to the YAML adds its
  checks automatically. The cost: the validator has to understand the topology model, so I put that in
  one `Topology` class that the injector, diagnoser and exporter all import.
- **Parallel `docker exec` instead of SSH or an automation framework.** It is simple and fast (one full
  pass takes about 2 s), but it ties the tool to containers. On real hardware the collect phase
  would be swapped for SSH, NETCONF or gNMI; the evaluate phase would not change.
- **Exit codes that mean something** (0 OK, 1 degraded, 2 crashed), so scripts can act on the result.
- **Warnings vs failures.** A different DR than intended is a warning: the network still works.

## Verification

The last line of a healthy run (the run time matches the Grafana panel in [chapter 12](12-monitoring.md)):

```text
NETWORK OK: 136/136 checks passed, 0 failed, 0 warnings, in 1.9 s
```

One full validation takes about **2 seconds** for 136 checks. After a fresh deployment, the protocols
need roughly 40 s to converge, so `deploy.sh` waits and re-checks until everything passes. When a check
fails, it says why, for example:

```text
   FAIL  a-core1 adjacency with a-acc1 on eth2: neighbor missing
```

## What went wrong

1. **The MTU check blamed the MTU for packet loss.** In my first blind test, a lossy link made the
   1500-byte ping fail, and the validator reported an MTU problem. Fixed by reporting "too big for the
   path" only when ping actually reports a smaller path MTU, and "no reply at all" otherwise.
   ([log entry 10](troubleshooting-log.md#10-the-validator-blamed-the-mtu-for-packet-loss))
2. **All control-plane checks passed while traffic between PE loopbacks looped.** That led to the
   `core` category. ([log entry 11](troubleshooting-log.md#11-a-stale-mpls-label-route-that-every-control-plane-check-missed))

## Lessons

- A check that passes for the wrong reason is worse than no check. Every check should be able to
  explain *why* it failed, in words a person can act on.
- Validate behaviour (routes, paths, TTLs), not just state (neighbors up).
