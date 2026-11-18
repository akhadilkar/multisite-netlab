# 00 · Overview: what this project is and how to read these docs

## The goal in one paragraph

This project builds a **realistic two-site company network entirely in software**, on one laptop.
Every "router" is real, industry-grade routing software (FRRouting) running in its own small
container, wired together by virtual cables. On top of that network we then build the things a
network-operations team actually needs: **automated configuration**, **automated health checks**,
a **fault injector** that breaks the network on purpose, a **diagnoser** that works out what broke,
**monitoring dashboards**, and an **AI assistant** that explains problems using only real evidence.

You do not need a networking background to follow along. Every chapter explains its concepts
from scratch, points to proper learning material, and shows the *real* output we got — including
everything that went wrong and how it was diagnosed.

## How each chapter is organised

| Section | What you get |
|---|---|
| **Goal** | What this stage adds and why it exists |
| **Concepts** | Plain-English explanations, then *"to go deeper"* pointers (RFCs, official docs, video search terms) |
| **Topology** | A diagram of what exists after this stage |
| **What we did** | The key files and commands, each with what it does |
| **Verification** | The real output we observed, and how to read it |
| **What went wrong** | Real problems, the evidence, the root cause and the fix |
| **Lessons** | What this teaches, and what it means for later stages |

## The finished network (as of stage 08)

```mermaid
flowchart LR
    subgraph siteA ["Site A · AS 65001 · 10.0.0.0/12"]
        hostsA["h1, h2 (DHCP)<br/>h3, dns-a"]
        ospfA["OSPF areas 0, 1, 2<br/>a-core1, a-core2, a-acc1, a-acc2"]
        aEdge["a-edge (ASBR, NAT)"]
    end

    subgraph core ["Provider backbone · AS 65100 · IS-IS + MPLS"]
        p1["p1 (PE)"]
        p2["p2 (P)"]
        p3["p3 (PE)"]
    end

    subgraph siteB ["Site B · AS 65002 · 10.16.0.0/12"]
        bEdge["b-edge (NAT)"]
        bR1["b-r1"]
        hb1["hb1"]
    end

    isp["ISP · AS 65000<br/>+ inet host"]

    hostsA --- ospfA --- aEdge
    aEdge <-->|eBGP| p1
    p1 ==>|labels| p2 ==>|labels| p3
    p1 -.->|backup link| p3
    p3 <-->|eBGP| bEdge
    bEdge --- bR1 --- hb1
    aEdge <-->|eBGP + NAT| isp
    bEdge <-->|eBGP + NAT| isp
    aEdge -.->|"GRE / IP-in-IP backup tunnels (via ISP)"| bEdge
```

## Project roadmap

| # | Part | Status |
|---|---|---|
| 1 | Environment (VM, Docker, containerlab, Git) | ✅ Done — [01](01-environment.md) |
| 2 | Site A: multi-area OSPF, DR/BDR, VLANs, DHCP, DNS | ✅ Done — [02](02-first-ospf-lab.md), [03](03-site-a-multi-area.md), [04](04-vlans-dhcp-dns.md) |
| 3 | Config generation from one YAML source of truth (Python + Jinja2) | ✅ Done — [03](03-site-a-multi-area.md) |
| 4 | eBGP to an emulated ISP, prefix filtering, NAT | ✅ Done — [05](05-ebgp-isp-nat.md) |
| 5 | IS-IS/MPLS backbone, Site B, GRE and IP-in-IP tunnels | ✅ Done — [06](06-mpls-backbone.md), [07](07-site-b-bgp-free-core.md), [08](08-tunnels-and-bfd.md) |
| 6 | Automated post-deployment validation (target: under 30 s) | ⬜ Planned |
| 7 | Fault injector (12 fault types, logged ground truth) | ⬜ Planned |
| 8 | Rule-based diagnoser, accuracy measured against the injector log | ⬜ Planned |
| 9 | Prometheus, Grafana, Go latency/loss probe | ⬜ Planned |
| 10 | LLM triage assistant, evaluated on injected incidents | ⬜ Planned |
| 11 | Polish: README, diagrams, demo | 🔄 In progress |

Real problems hit along the way are collected in the [troubleshooting log](troubleshooting-log.md).
Unfamiliar terms are explained in the [glossary](glossary.md).

## A note on the addresses used

All "public" addresses in this lab come from ranges reserved for documentation
([RFC 5737](https://www.rfc-editor.org/rfc/rfc5737)): `192.0.2.0/24`, `198.51.100.0/24` and
`203.0.113.0/24`. They are the networking equivalent of `example.com` — safe to publish, never
routed on the real internet. Internal addresses use private `10.x` space
([RFC 1918](https://www.rfc-editor.org/rfc/rfc1918)).
