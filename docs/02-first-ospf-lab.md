# 02 · The first lab: two routers running OSPF

## Goal

Build the smallest meaningful network — two routers, one cable — get them to discover each other and
exchange routes, then **break it on purpose** and understand exactly why it broke. Every later fault
and diagnosis rule in this project is a variation on this experiment.

## Concepts

### Routing and routing protocols
A router forwards packets towards their destination using a **routing table**: a list of
"to reach network X, send to neighbor Y". Typing every entry by hand doesn't scale, so routers run
**routing protocols** that discover neighbors and build these tables automatically.

### OSPF (Open Shortest Path First)
A **link-state** protocol. Each router describes its own links, floods that description to every
other router, so all routers end up with the **same map** of the network. Each then independently
computes the shortest path to every destination (Dijkstra's algorithm, which OSPF calls **SPF**).

### Neighbors, hellos and adjacency
Routers find each other by sending small **hello** packets (every 10 s by default). If no hello
arrives within the **dead interval** (40 s), the neighbor is declared dead. Two neighbors must agree
on several settings — including both timers — or they refuse to talk.

A neighbor relationship moves through states:
`Down → Init → 2-Way → ExStart → Exchange → Loading → Full`.
**Full** means the two routers have completely synchronised their maps.

### DR election
On an Ethernet-type link, OSPF elects a **Designated Router (DR)** to reduce chatter. Before electing,
routers wait out a **Wait timer** equal to the dead interval (40 s). Until then, neighbors sit in
`2-Way` and exchange no routes.

### Loopback interface
A virtual interface that never goes down. Its address serves as the router's stable identity.

### Administrative distance and metric
In a route like `[110/10]`, **110** is the administrative distance — how much the router trusts this
*source* compared with others (lower wins; OSPF is 110, connected routes are 0). **10** is the OSPF
**cost** (metric) to the destination.

**To go deeper:** [RFC 2328 (OSPF version 2)](https://www.rfc-editor.org/rfc/rfc2328), sections 1–4
and 10 (neighbor state machine); [FRR OSPF documentation](https://docs.frrouting.org/en/latest/ospfd.html);
video searches *"OSPF neighbor states explained"*, *"OSPF DR BDR election"*.
**Practice:** Cisco Packet Tracer (free via Cisco Networking Academy) — two routers, OSPF, watch
`show ip ospf neighbor`.

## Topology

```mermaid
flowchart LR
    r1["r1<br/>loopback 1.1.1.1"]
    r2["r2<br/>loopback 2.2.2.2"]
    r1 ---|"eth1 10.0.12.1/30 — 10.0.12.2/30 eth1<br/>OSPF area 0"| r2
```

## What I built

**`lab.clab.yml`** — the containerlab topology: two FRR containers and one link. It still uses FRR
10.7.1, the version I started with; the main lab later moved to 10.6.2 after an ospfd crash
([log entry 5](troubleshooting-log.md#5-ospfd-crash-loop-on-a-core2-frr-1071)). Two routers never
triggered it.

**`daemons`** — FRR's list of which protocol programs to start; `ospfd=yes` turns on OSPF.

**`frr.conf`** (r1; r2 mirrors it):
```text
frr defaults traditional
hostname r1
service integrated-vtysh-config
interface lo
 ip address 1.1.1.1/32
 ip ospf area 0
interface eth1
 ip address 10.0.12.1/30
 ip ospf area 0
router ospf
 ospf router-id 1.1.1.1
```

**Deploy and inspect:**
```bash
containerlab deploy -t lab.clab.yml
docker exec clab-starter-r1 vtysh -c "show ip ospf neighbor"
docker exec clab-starter-r1 vtysh -c "show ip route ospf"
docker exec clab-starter-r1 ping -c 3 2.2.2.2
```
`docker exec <container> <command>` runs a command inside one router; `vtysh -c` runs one FRR CLI command.

## Verification

```text
Neighbor ID     Pri State           Up Time   ...
2.2.2.2           1 Full/DR         7m10s     ...

O>* 2.2.2.2/32 [110/10] via 10.0.12.2, eth1

64 bytes from 2.2.2.2: seq=0 ttl=64 time=1.114 ms   (3/3 replies)
```

- **`Full/DR`** — fully synchronised; r2 won the DR election because priorities tied (both 1) and its
  router ID is higher.
- **`O>*`** — learned via OSPF (`O`), selected as best (`>`), installed in the forwarding table (`*`).

## The deliberate break: hello-timer mismatch

```bash
docker exec clab-starter-r1 vtysh -c "configure terminal" -c "interface eth1" -c "ip ospf hello-interval 5"
```
FRR showed `Hello 5s, Dead 20s` — it automatically set the dead interval to 4× hello. About 45 seconds
later, r1's neighbor table was **empty** and the ping failed with **100% loss**: the two routers now
disagreed on timers, so each rejected the other's hellos, the dead timer expired, and the adjacency
collapsed. Removing the setting restored it.

This exact failure is one of the twelve fault types the fault injector will automate later.

## What went wrong

1. **Checked too early.** The first check showed `2-Way/DROther` and a failed ping after only 5 seconds
   — the routers were still inside the 40-second Wait timer. Nothing was broken; the check was premature.
   ([log](troubleshooting-log.md#2-ospf-looked-broken--checked-before-the-wait-timer))
2. **Noisy warnings** about a missing `/etc/frr/vtysh.conf` and "processing failure: 11". Cosmetic; fixed
   by mounting a one-line `vtysh.conf`. ([log](troubleshooting-log.md#3-vtyshconf-warnings))

## Lessons

- Protocol timers are part of correctness. Any automated check must wait for convergence before
  judging the network.
- A fault becomes diagnosable once you can state the causal chain:
  *timers mismatch → hellos rejected → dead timer expires → neighbor gone → route gone → ping fails.*
  The diagnoser in part 8 will encode exactly such chains.
