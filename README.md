# Multi-Site Routed Network with Automated Fault Diagnosis

A two-site enterprise network with an ISP and an MPLS provider backbone, built entirely in software
with **containerlab** and **FRRouting**, generated from a single YAML source of truth.

**Stack:** Python · Jinja2 · FRRouting · containerlab · OSPF · BGP · IS-IS · MPLS/LDP · GRE · BFD ·
Prometheus · Grafana · Go *(monitoring and later stages in progress)*

```mermaid
flowchart LR
    subgraph siteA ["Site A · AS 65001"]
        hostsA["Hosts on VLANs 10/20<br/>DHCP relay + DNS"]
        ospfA["Multi-area OSPF<br/>areas 0, 1, 2 · DR/BDR"]
        aEdge["a-edge · ASBR · NAT"]
    end
    subgraph core ["Provider backbone · AS 65100"]
        p1["p1 PE"]
        p2["p2 P"]
        p3["p3 PE"]
    end
    subgraph siteB ["Site B · AS 65002"]
        bEdge["b-edge · NAT"]
        hb1["b-r1 · hb1"]
    end
    isp["ISP · AS 65000"]

    hostsA --- ospfA --- aEdge
    aEdge <-->|eBGP| p1
    p1 ==>|"IS-IS + MPLS labels"| p2 ==> p3
    p3 <-->|eBGP| bEdge --- hb1
    aEdge <-->|"eBGP, prefix filters"| isp
    bEdge <-->|eBGP| isp
    aEdge -.->|"GRE / IP-in-IP backup + BFD"| bEdge
```

## Features

| Feature | Status |
|---|---|
| Multi-area OSPF with ABRs, ASBR, DR/BDR election on a shared segment | ✅ |
| VLANs (router-on-a-stick), DHCP with relay, DNS | ✅ |
| eBGP to an emulated ISP with inbound and outbound prefix filtering, NAT | ✅ |
| 3-router IS-IS + MPLS (LDP) backbone; BGP-free core with PE iBGP | ✅ |
| Second site; GRE and IP-in-IP backup tunnels; local-preference failover; BFD | ✅ |
| All router configs generated from one YAML file (Python + Jinja2) | ✅ |
| Automated post-deployment validation | ⬜ planned |
| Fault injector (12 fault types) and rule-based diagnoser | ⬜ planned |
| Prometheus, Grafana and a Go loss/latency probe | ⬜ planned |
| LLM triage assistant answering only from collected command output | ⬜ planned |

## Highlights so far

- **BGP-free core:** the core router `p2` has no route to either site (`Network unreachable`), yet
  carries all inter-site traffic as MPLS labels.
- **Failover tested three ways:** a backbone link loss (IS-IS reroute), loss of the backbone
  (switch to GRE), and loss of GRE (switch to IP-in-IP).
- **A one-sided tunnel failure** caught on a packet capture and fixed with BFD.
- **An intermittent FRR crash** isolated with a controlled A/B experiment across 30 deployments
  (2/15 crashes with OSPF area-range summarization vs 0/15 without).

Details: [troubleshooting log](docs/troubleshooting-log.md).

## Quick start

Requirements: a Linux host (or VM) with Docker, containerlab, Python 3, and the kernel modules
`mpls_router`, `mpls_iptunnel`, `ip_gre`, `ipip` loaded.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker build -t netlab/frr:10.6.2 images/frr
docker build -t netlab/host:latest images/host
./deploy.sh topology/netlab.yml
```

Then, for example:
```bash
docker exec a-edge vtysh -c "show bgp summary"
docker exec h1 traceroute -n 10.16.10.10
```

## Repository layout

```text
topology/netlab.yml     single source of truth for the whole network
templates/              Jinja2 templates (FRR, dnsmasq) and the base daemons file
generate.py             renders configs, host scripts and the containerlab topology
deploy.sh               generate + prepare bridges + deploy + start services
images/                 Dockerfiles for the router and host images
tools/                  helper scripts (e.g. ospf-stability.sh crash-rate test)
labs/00-starter/        the first hand-written two-router lab
docs/                   step-by-step documentation (start at docs/00-overview.md)
```

## Documentation

Written for readers without a networking background — each chapter explains the concepts, links to
deeper material, and shows real output, including what went wrong.

0. [Overview](docs/00-overview.md)
1. [Environment](docs/01-environment.md)
2. [First OSPF lab](docs/02-first-ospf-lab.md)
3. [Site A: multi-area OSPF from YAML](docs/03-site-a-multi-area.md)
4. [VLANs, DHCP relay, DNS](docs/04-vlans-dhcp-dns.md)
5. [eBGP, prefix filtering, NAT](docs/05-ebgp-isp-nat.md)
6. [IS-IS + MPLS backbone](docs/06-mpls-backbone.md)
7. [Site B and the BGP-free core](docs/07-site-b-bgp-free-core.md)
8. [Backup tunnels and BFD](docs/08-tunnels-and-bfd.md)
- [Troubleshooting log](docs/troubleshooting-log.md) · [Glossary](docs/glossary.md)
