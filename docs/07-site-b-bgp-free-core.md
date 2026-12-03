# 07 · Site B and the BGP-free core

## Goal

Add a second site and connect both sites across the MPLS backbone. The backbone's edge routers talk
BGP with the sites and with each other, while the core router **knows nothing about the sites' routes
yet still carries their traffic** — the main reason providers use MPLS.

## Concepts

### PE and P routers
- **PE (Provider Edge):** p1 and p3. They talk to customers and know customer routes.
- **P (Provider core):** p2. It only switches labels and runs no BGP.

### iBGP, update-source and next-hop-self
- **iBGP** is BGP *within* one AS. p1 and p3 exchange the sites' routes over a session between their
  **loopbacks** (`update-source lo`), so the session survives any single link failure.
- **next-hop-self:** when p1 passes Site A's route to p3, it lists *itself* (`10.100.0.1`) as the next
  hop. p3 reaches `10.100.0.1` through an LDP label, so Site A's traffic automatically rides an MPLS path.
- iBGP **split horizon**: routes learned from one iBGP peer are not passed to another iBGP peer (fine
  here — there are only two PEs).

### The BGP-free core
Because packets cross the core as labels, p2 never needs to know `10.0.0.0/12` or `10.16.0.0/12`.
Fewer routes in the core means cheaper, more stable core routers.

### Aggregates
Each site announces one summary to the backbone: Site A **`10.0.0.0/12`** (covering `10.0`–`10.15`),
Site B **`10.16.0.0/12`**. A `blackhole` static route anchors each aggregate so BGP can announce it.
Filters on both sides accept only the expected aggregate, so the internet default can never leak into
the backbone.

**To go deeper:** RFC 4271 section 9 (route selection) and section 5.1.3 (NEXT_HOP);
video searches *"iBGP vs eBGP"*, *"BGP next-hop-self"*, *"BGP free core MPLS"*.

## Topology

```mermaid
flowchart LR
    subgraph siteA ["Site A · AS 65001 · 10.0.0.0/12"]
        aEdge["a-edge"]
    end
    subgraph core ["Backbone · AS 65100 · IS-IS + LDP"]
        p1["p1 (PE)"]
        p2["p2 (P, no BGP)"]
        p3["p3 (PE)"]
    end
    subgraph siteB ["Site B · AS 65002 · 10.16.0.0/12"]
        bEdge["b-edge"]
        bR1["b-r1"]
        hb1["hb1 · 10.16.10.10"]
    end
    isp["ISP · AS 65000"]

    aEdge <-->|eBGP| p1
    p1 ==>|labels| p2 ==>|labels| p3
    p1 <-.->|"iBGP between loopbacks"| p3
    p3 <-->|eBGP| bEdge
    bEdge ---|OSPF| bR1 --- hb1
    aEdge <-->|"eBGP + NAT"| isp
    bEdge <-->|"eBGP + NAT"| isp
```

## What I built

- Template: BGP neighbors can be iBGP (no route-maps required), with `update-source` and `next-hop-self`.
- YAML: a-edge gained a backbone port, the `10.0.0.0/12` aggregate and `BB-IN`/`BB-OUT` filters; p1 and
  p3 became PEs (eBGP to their customer accepting only that customer's aggregate, iBGP to each other);
  Site B mirrors Site A's edge design (b-edge with its own ISP link and NAT, one internal router b-r1,
  one host hb1).

## Verification

```text
# p1: both sessions Established
10.100.0.3    4  65100 ... 00:11:03   1   1   pe-p3
10.100.101.2  4  65001 ... 00:11:30   1   2   site-a

# THE key line: a BGP-learned route sent over an LDP label
10.16.0.0/12 encap mpls 17 via 10.100.12.2 dev eth1 proto bgp

# p2 genuinely does not know Site B exists
$ ip route get 10.16.10.10   →   RTNETLINK answers: Network unreachable

# ...yet carries its traffic
h1 → hb1: ttl=56 (8 routers)
traceroute: 10.1.10.1, 10.1.0.1, 10.0.0.1, 10.100.101.1, * * *, 10.100.23.2, 10.100.102.2, 10.16.0.2, 10.16.10.10

# Captured on p2:
MPLS (label 17, tc 0, [S], ttl 60) IP 10.1.10.168 > 10.16.10.10: ICMP echo request
```

- **Hop 5 is `* * *`:** Linux does not send "time exceeded" replies for *labelled* packets, so p2 is
  invisible to traceroute — a real-world MPLS trait.
- p1 sent **2** prefixes to a-edge: Site B's aggregate, and Site A's own route echoed back (discarded by
  loop prevention and `BB-IN`).
- Site B also reached the internet through its own NAT (`ttl=61`).

## What went wrong

Nothing broke at this stage.

## Lessons

- The design proves itself with one command on the core router: no route, yet traffic flows.
- Filter every eBGP boundary even inside "your own" provider — PEs accept only each customer's aggregate.
