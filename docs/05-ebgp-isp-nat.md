# 05 · eBGP to an ISP, prefix filtering and NAT

## Goal

Connect Site A to an emulated internet service provider using **BGP**, the protocol that connects
organisations to each other. Protect the site with **filters in both directions**, share the internet
connection with every internal host via **OSPF default-route injection** and **NAT**.

## Concepts

### Autonomous System (AS)
A network under one organisation's control, identified by a number. Here: Site A is AS 65001, the ISP
is AS 65000 (private-use numbers).

### BGP and eBGP
**BGP** exchanges reachability between networks. **eBGP** is BGP *between* different ASes. Each route
carries an **AS_PATH** — the list of ASes it has crossed — which also prevents loops: a router discards
any route whose AS_PATH already contains its own AS.

### Prefix filtering: prefix-lists and route-maps
- A **prefix-list** matches routes by address range. `10.0.0.0/8 le 32` means "this block and anything
  more specific inside it".
- A **route-map** is the policy wrapper: "permit routes matching this list; deny everything else".
- **Inbound** filtering stops bad routes coming in (private "bogon" ranges, your own block echoed back).
  This matters because eBGP's administrative distance (20) beats OSPF's (110): accepting an ISP route
  for `10.1.0.0/16` would **hijack** traffic meant for area 1.
- **Outbound** filtering ensures you only announce what you own (here `192.0.2.0/24`), so private
  space never leaks.
- FRR refuses to exchange eBGP routes until a policy exists in each direction — a deliberate safety
  default.

### ASBR and external routes
An **ASBR** injects routes from outside OSPF. a-edge turns its BGP-learned default route into an OSPF
**type 5 (external) LSA**, so every Site A router learns "unknown destinations → a-edge". It is
conditional: if the BGP session drops, the default is withdrawn automatically. Metric type **E2** keeps
a flat cost regardless of internal distance.

### NAT (source NAT)
The ISP has no route back to private `10.x` addresses. a-edge rewrites each outgoing packet's source to
its public address `192.0.2.1` and translates the replies back — exactly what a home router does.

**To go deeper:** [RFC 4271 (BGP-4)](https://www.rfc-editor.org/rfc/rfc4271) sections 1–3 and 9;
[RFC 3022 (NAT)](https://www.rfc-editor.org/rfc/rfc3022);
[FRR BGP documentation](https://docs.frrouting.org/en/latest/bgp.html);
video searches *"BGP explained"*, *"BGP session states"*, *"prefix list vs route map"*,
*"OSPF E1 vs E2"*, *"NAT vs PAT"*.
**Practice:** Packet Tracer eBGP between two ASes; `default-information originate` on an ASBR.

## Topology

```mermaid
flowchart LR
    subgraph siteA ["Site A · AS 65001"]
        core["OSPF core"]
        aEdge["a-edge (ASBR, NAT)"]
        fin{{"ISP-IN filter"}}
        fout{{"ISP-OUT filter"}}
    end
    subgraph ispAS ["ISP · AS 65000"]
        isp["isp"]
        inet["inet · 203.0.113.10"]
    end
    core ---|"OSPF + default (E2)"| aEdge
    aEdge <-->|"eBGP · 198.51.100.0/30"| isp
    isp -->|"default, 203.0.113.0/24, bogons"| fin
    fin -->|"default, 203.0.113.0/24"| aEdge
    aEdge --> fout
    fout -->|"192.0.2.0/24 only"| isp
    isp --- inet
```

## What I built

- Renamed the topology to `topology/netlab.yml`: one file for the whole network from here on.
- Added the ISP (deliberately "sloppy": it leaks `10.1.0.0/16` and `192.168.0.0/16`) and the `inet` host.
- Templates gained static routes, prefix-lists, route-maps, BGP, and optional OSPF.
- The generator now **derives the daemons** each router needs (OSPF area → `ospfd`, `bgp` section →
  `bgpd`), removes containerlab's **management default route** from every router, and uses short
  container names.
- a-edge got `default-information originate` and an `iptables` SNAT rule.

## Verification

```text
# BGP session up; 2 routes accepted, 1 sent
198.51.100.1  4  65000 ... 00:04:15   2   1   isp

# What the ISP sent BEFORE filtering (5 routes, 3 filtered)
0.0.0.0/0        65000 i
10.1.0.0/16      65000 i       ← bogon, rejected (would hijack area 1)
192.0.2.0/24     65000 65001 i ← Site A's own block echoed back, rejected
192.168.0.0/16   65000 i       ← bogon, rejected
203.0.113.0/24   65000 i

# What the ISP learned from Site A
192.0.2.0/24   198.51.100.2   65001 i     ← only the public block
```

```text
a-acc2: default via 10.2.0.1 dev eth1 proto ospf      ← default spread through OSPF
LSDB:   AS-external-LSA 0.0.0.0/0, Advertising Router 10.255.0.1, Metric Type 2
h1 → inet: ttl=60;  path a-acc1 → a-core1 → a-edge → isp → inet
NAT:    SNAT ... to:192.0.2.1   (7 packets — first packet of each connection)
```

The echoed `192.0.2.0/24` was rejected twice over — by BGP loop prevention and by the prefix-list.
That is defence in depth.

## What went wrong

Nothing broke at this stage — partly thanks to the earlier lessons: removing the management default
route means a missing route now produces a clear "Network unreachable" naming the router at fault.

## Lessons

- Filter both directions at every external boundary. The sloppy ISP demonstrates *why*: without
  `ISP-IN`, a leaked `10.1.0.0/16` would have hijacked internal traffic.
- Make failures visible. A network that silently routes around a fault is much harder to diagnose.
