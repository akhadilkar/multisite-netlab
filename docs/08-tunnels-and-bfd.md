# 08 · Backup tunnels, failover and BFD

## Goal

Give the sites a **backup path** that does not depend on the backbone: **GRE** and **IP-in-IP**
tunnels across the ISP. Make the backbone the preferred path, fail over automatically, and then break
things deliberately to prove failover works — which uncovered a classic one-sided failure, fixed with
**BFD**.

## Concepts

### Tunnels
A packet placed *inside* another packet. a-edge wraps a Site A → Site B packet in an outer packet
addressed `192.0.2.1 → 198.51.100.129`. The ISP sees only the outer packet and delivers it; b-edge
unwraps it. The sites behave as if directly connected, although the ISP knows nothing about `10.x`.

### GRE vs IP-in-IP
- **IP-in-IP** — the simplest wrapper: 20 extra bytes, IPv4 only.
- **GRE** — adds a small header (24 bytes total overhead) and can carry other protocols too.
- Both shrink the space left for payload, which is why tunnels are a classic source of **MTU problems**
  (the GRE interface defaulted to MTU 1476 = 1500 − 24).

### BGP local preference
"How much do *I* prefer this exit" — higher wins, and it is compared **before** AS-path length.
Backbone 100 > GRE 50 > IP-in-IP 40, so the direct tunnel's shorter AS path does not win.

### BGP timers and BFD
BGP notices a dead neighbor when its **hold timer** (180 s default) expires without keepalives.
**BFD** (Bidirectional Forwarding Detection) is a tiny, fast hello protocol (here every 300 ms) that
tells BGP within about a second that a path stopped working — on **both** ends.

**To go deeper:** [RFC 2784 (GRE)](https://www.rfc-editor.org/rfc/rfc2784),
[RFC 2003 (IP-in-IP)](https://www.rfc-editor.org/rfc/rfc2003),
[RFC 5880 (BFD)](https://www.rfc-editor.org/rfc/rfc5880) introduction,
[FRR BFD docs](https://docs.frrouting.org/en/latest/bfd.html);
video searches *"GRE tunnel explained"*, *"BGP best path selection"*, *"BFD explained"*.
**Practice:** Packet Tracer GRE tunnel across a third router; walk through the BGP best-path order
(weight → local-pref → locally originated → AS-path length → origin → MED …).

## Topology

```mermaid
flowchart LR
    aEdge["a-edge · 192.0.2.1"]
    bEdge["b-edge · 198.51.100.129"]
    subgraph core ["MPLS backbone · local-pref 100 · primary"]
        p1["p1"] ==> p2["p2"] ==> p3["p3"]
    end
    isp["ISP (tunnel underlay)"]
    aEdge ==>|primary| p1
    p3 ==> bEdge
    aEdge -.->|"GRE 10.200.0.0/30 · lp 50 · BFD"| isp
    aEdge -.->|"IP-in-IP 10.200.0.4/30 · lp 40 · BFD"| isp
    isp -.-> bEdge
```

## What I built

- Loaded the `ip_gre` and `ipip` kernel modules on the VM (persisted in `/etc/modules-load.d/`).
- YAML: each edge gained `tunnels` (mode, local and remote **public loopback** endpoints), tunnel
  interface addresses, two extra eBGP sessions (one per tunnel), and route-maps setting local preference.
- Template: route-maps can `set local-preference`; neighbors can enable `bfd`.
- Generator: creates tunnel interfaces at start; switches on `bfdd` where any neighbor uses BFD.

## Verification and failure tests

**Normal state** — three paths to Site B, backbone best:
```text
65100 65002  10.100.101.1  best (Local Pref)
65002        10.200.0.2    localpref 50
65002        10.200.0.6    localpref 40
```

**Failure 1 — backbone-internal link (p1–p2) down:** IS-IS rerouted over the backup link
(`… 10.100.101.1 → 10.100.13.2 → …`). The sites never noticed.

**Failure 2 — Site A loses the backbone:** GRE became best; traceroute showed the whole ISP crossing as
one hop (`10.200.0.2`); the ISP captured:
```text
IP 192.0.2.1 > 198.51.100.129: GREv0 ... IP 10.1.10.110 > 10.16.10.10: ICMP echo request
IP 198.51.100.129 > 192.0.2.1: GREv0 ... IP 10.16.10.10 > 10.1.10.110: ICMP echo reply
```

**Failure 3 — GRE also down (on a-edge only): it failed.** Requests left as IP-in-IP, no replies came
back. See below.

**After adding BFD, Failure 3 again:**
```text
b-edge BFD peers before:  10.200.0.1 up   10.200.0.5 up
b-edge BFD peers after:   10.200.0.1 down 10.200.0.5 up
b-edge best path:         10.200.0.5  localpref 40  (IP-in-IP)
captured inside IP-in-IP: 10.200.0.5 > 10.200.0.6.3784: BFDv1, Control, State Up
```
BFD detected the dead GRE path on b-edge within seconds, even though b-edge's own tunnel interface
never changed state.

## What went wrong

1. **The one-sided failure (the important one).** Downing `gre1` on a-edge made a-edge switch to
   IP-in-IP immediately — but a GRE tunnel has no "cable" whose loss the far end can sense (its state is
   `UNKNOWN`). **b-edge still believed GRE was alive** and kept sending replies (and even BGP keepalives)
   into the dead tunnel until its 180 s hold timer would expire. Result: asymmetric routing into a
   black hole. The diagnosis was confirmed by a capture showing requests arriving as IP-in-IP and
   replies leaving as GRE. Fix: **BFD**. ([log](troubleshooting-log.md#8-the-one-sided-tunnel-failure))
2. **The BFD fix didn't apply at first** — a regex in the YAML patch used `\w+`, which does not match
   hyphens, so `GRE-IN` never matched. ([log](troubleshooting-log.md#7-bfd-not-running--patch-regex-did-not-match))
3. **An intermittent ospfd crash on an ABR** surfaced during the BFD retest (Site A lost its default
   route). Measured and isolated to OSPF area-range summarization.
   ([log](troubleshooting-log.md#9-intermittent-ospfd-crash-on-abrs--measured-and-isolated))

## Lessons

- **Physical failures and logical failures behave differently.** Both ends see a cable failure
  instantly; a tunnel or a path through a switch can fail on one side only. Fast liveness detection
  (BFD) is how real networks close that gap.
- This one-sided failure is exactly the kind of subtle fault the diagnoser and the LLM assistant should
  later explain: *"a-edge and b-edge disagree about the GRE path's health."*
