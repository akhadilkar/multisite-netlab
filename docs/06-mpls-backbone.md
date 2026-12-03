# 06 · The provider backbone: IS-IS and MPLS (LDP)

## Goal

Build a three-router **provider backbone** of the kind telecom carriers run: **IS-IS** as the internal
routing protocol and **MPLS** label switching, with labels distributed by **LDP**. Include a backup link
so link failures have somewhere to go.

## Concepts

### IS-IS
A link-state protocol like OSPF (every router builds the full map, then computes shortest paths),
favoured by large providers. Differences worth knowing:
- It runs **directly over Ethernet**, not over IP.
- Each router has a **NET** address such as `49.0001.0101.0000.0001.00`: `49` = private,
  `0001` = area, the middle part = system ID (here derived from the loopback `10.100.0.1`),
  `.00` = required suffix.
- It has two levels; this backbone uses **level 2** only.

### MPLS (Multiprotocol Label Switching)
Instead of every router looking up the destination IP address, the first router attaches a short
**label** and core routers forward purely by label — like a parcel sorting code. The labelled path is
an **LSP** (label-switched path). Each router keeps a **label forwarding table** (LFIB):
"label in → action (swap/pop) → next hop".

### LDP (Label Distribution Protocol)
Neighbors agree which label means which destination. LDP assigns labels to every prefix IS-IS knows,
so MPLS paths automatically follow IS-IS's shortest paths.

### Penultimate hop popping (PHP)
The router one hop *before* the destination removes the label (`implicit-null`), so the final router
does a single ordinary IP lookup instead of two lookups.

### Kernel MPLS on Linux
FRR decides labels; the Linux kernel applies them. Each router needs
`net.mpls.platform_labels` (size of the label table, 0 = disabled by default) and
`net.mpls.conf.<interface>.input=1` (accept labelled packets on that link).

**To go deeper:** [RFC 3031 (MPLS architecture)](https://www.rfc-editor.org/rfc/rfc3031) sections 1–3;
[RFC 5036 (LDP)](https://www.rfc-editor.org/rfc/rfc5036);
[RFC 1195 (IS-IS for IP)](https://www.rfc-editor.org/rfc/rfc1195);
[FRR IS-IS](https://docs.frrouting.org/en/latest/isisd.html) and
[FRR LDP](https://docs.frrouting.org/en/latest/ldpd.html) docs;
video searches *"MPLS explained"*, *"MPLS penultimate hop popping"*, *"IS-IS vs OSPF"*.
**Practice:** open a sample MPLS capture from the Wireshark wiki ("SampleCaptures") and find the label,
TC, S and TTL fields.

## Topology

```mermaid
flowchart LR
    p1["p1 · 10.100.0.1"]
    p2["p2 · 10.100.0.2"]
    p3["p3 · 10.100.0.3"]
    p1 ==>|"10.100.12.0/30 · metric 10"| p2
    p2 ==>|"10.100.23.0/30 · metric 10"| p3
    p1 -.->|"10.100.13.0/30 · metric 100 (backup)"| p3
```

## What I built

- YAML: each backbone router has `isis: {net: …}`, `ldp: true`, and `isis_metric` per core link.
- Template: IS-IS on the loopback (passive) and core links (point-to-point, with metric); `mpls ldp`
  enabled on exactly the IS-IS links.
- Generator: routers with `isis`/`ldp` automatically get `isisd`/`ldpd`, and run the two kernel MPLS
  `sysctl` settings at start.

## Verification

```text
# IS-IS neighbors on p1
p2   eth1   2  Up
p3   eth2   2  Up

# Route to p3's loopback: via p2, with a label
I>* 10.100.0.3/32 [115/30] via 10.100.12.2, eth1, label 17

# LDP sessions
ipv4 10.100.0.2  OPERATIONAL
ipv4 10.100.0.3  OPERATIONAL

# p2's label table
16  LDP  10.100.12.1  implicit-null
17  LDP  10.100.23.2  implicit-null
18  LDP  10.100.23.2  implicit-null
18  LDP  10.100.12.1  implicit-null

# Kernel route on p1
10.100.0.3 encap mpls 17 via 10.100.12.2 dev eth1 proto isis
```

- Cost **30** = 10 + 10 for the two links, plus IS-IS's default metric of 10 for the loopback itself.
  The direct backup path would cost 110.
- p2 pops labels towards p1 and p3 (`implicit-null`): that is PHP.
- Label 18 appears twice because the p1–p3 link subnet is equally far via p1 and via p3 — **ECMP**.

**Labels on the wire** (captured on p2 while p1 pinged p3's loopback):
```text
MPLS (label 17, tc 0, [S], ttl 64) IP 10.100.0.1 > 10.100.0.3: ICMP echo request
IP 10.100.0.3 > 10.100.0.1: ICMP echo reply                ← unlabelled: PHP towards p1
IS-IS, p2p IIH, src-id 0101.0000.0002, length 9497
```
`[S]` marks the bottom of the label stack. The IS-IS hello is **9497 bytes**: IS-IS pads hellos to the
interface MTU (9500 here) so neighbors with mismatched MTUs fail to become adjacent — useful for the
MTU-mismatch fault later.

## What went wrong

Nothing broke. The day-one check that the MPLS kernel modules load paid off here.

## Lessons

- MPLS is easiest to understand by *watching* it: one capture showing a labelled request and an
  unlabelled reply explains PHP better than a page of text.
- IS-IS hello padding is a built-in MTU check; remember it when injecting MTU faults.
