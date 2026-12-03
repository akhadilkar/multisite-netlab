# Multi-Site Routed Network with Automated Fault Diagnosis

[![tests](https://github.com/akhadilkar/multisite-netlab/actions/workflows/tests.yml/badge.svg)](https://github.com/akhadilkar/multisite-netlab/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

I built a two-site company network with an ISP and an MPLS provider backbone, entirely in software on
one laptop, generated from a single YAML file. Then I built the operations tooling around it: automated
validation, a fault injector, a rule-based diagnoser, monitoring, and an LLM triage assistant, each
**measured against known ground truth**.

**Stack:** Python · Jinja2 · FRRouting · containerlab · Docker · OSPF · BGP · IS-IS · MPLS/LDP · GRE ·
IP-in-IP · BFD · Prometheus · Grafana · Go · Gemini API / Ollama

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

## Why I built it

I'm aiming for network production and reliability engineering roles, where the job is not only
knowing how OSPF or BGP work, but keeping a network healthy with software: generating configs,
checking them, noticing when something breaks, and finding out why, fast. I wanted one project that
shows both halves, built with real routing software rather than simulators, and evaluated the way an
engineer would evaluate a tool: against known answers, with the misses reported.

I only had a MacBook, so everything runs in a Linux VM with containers. That constraint turned out
to be useful: the whole network can be torn down and rebuilt with one command, which is what makes
injecting and scoring dozens of faults unattended practical.

## Results at a glance

| Part | Result (measured) | Details |
|---|---|---|
| Network | 11 FRR routers, 6 hosts; multi-area OSPF, eBGP with prefix filtering and NAT, IS-IS/MPLS backbone with a BGP-free core, GRE and IP-in-IP backup tunnels with BFD | [ch. 02–08](docs/00-overview.md) |
| Config generation | every router config generated from one YAML file | [ch. 03](docs/03-site-a-multi-area.md) |
| Validation | **136 checks** (adjacencies, routes, paths by TTL, path MTU, DNS, daemons) in **about 2 s** | [ch. 09](docs/09-validation.md) |
| Fault injection | **12 fault types**, 163 possible targets, ground truth logged; smoke test 12/12 detected and recovered | [ch. 10](docs/10-fault-injection.md) |
| Rule-based diagnoser | **60/60** randomised incidents correct (5 per fault type), **median 5.2 s** | [ch. 11](docs/11-diagnoser.md) |
| Monitoring | Prometheus + Grafana (12 panels) + a Go UDP probe; latency and loss faults visible within seconds | [ch. 12](docs/12-monitoring.md) |
| Tests | offline replay of the diagnoser on all 72 saved incidents, plus regression and generator tests, run by GitHub Actions on every push | [ch. 11](docs/11-diagnoser.md#offline-replay-and-tests) |
| LLM triage | same 60 incidents, evidence only: **Gemini 4 Hydrogen 59/60 (98%)**, every quote verified, median 6.4 s, $2.10 in total; its one miss came from a bug in my evidence builder, and it answered correctly once that was fixed; Gemini 3.5 Flash Lite 41/60 (68%), 95% of quotes verified; local qwen3:8b 3/20 (15%), stopped early: about 4 min per answer | [ch. 13](docs/13-llm-triage.md) |

![Grafana during a latency fault and then a loss fault](docs/img/dashboard-faults.png)

## How it works

```mermaid
flowchart LR
    yaml["netlab.yml<br/>single source of truth"] --> gen["generate.py<br/>+ Jinja2"] --> dep["deploy.sh<br/>containerlab"]
    dep --> val["validate.py<br/>136 checks"]
    inj["inject.py<br/>12 faults"] -->|"breaks the lab;<br/>logs ground truth"| dep
    val --> diag["diagnose.py<br/>rules vs intent"]
    val --> llm["triage.py<br/>LLM, evidence only"]
    diag --> score["scored against<br/>ground truth"]
    llm --> score
    val --> mon["exporter + Go probe<br/>→ Prometheus → Grafana"]
```

## What this project shows

- **Protocol depth:** I configured, verified and broke OSPF (areas, ABR/ASBR, DR/BDR), BGP (eBGP/iBGP,
  filters, local preference, next-hop-self), IS-IS, MPLS/LDP, tunnels and BFD, and debugged them from
  logs and packet captures, not just from config.
- **Network automation:** configs, host setup and the topology are generated from one YAML file; the
  validator, injector, diagnoser and exporter all read the same model of the design.
- **Reliability thinking:** checks that verify behaviour (paths, TTLs, MTU) rather than "the device
  answers"; automatic redeploys when a daemon crashes; monitoring with known artifacts explained.
- **Honest evaluation:** scoring rules fixed before the runs, a dev/test split, per-type results,
  disclosed limits, and an error analysis of every LLM miss.

## Key design decisions and trade-offs

- **One YAML model of intent, many consumers.** Adding a router adds its configs, checks and fault
  targets. Trade-off: some rules live in code rather than in the YAML (for example "LDP runs on IS-IS
  interfaces"), and the LLM evaluation showed exactly that as a weakness.
- **`docker exec` for collection.** Simple and fast (about 2 s for everything); on real hardware this
  layer would become SSH, NETCONF or gNMI while the checks stay the same.
- **Rules first, LLM second.** Rules are explainable, free and fast, and they can't invent evidence. The LLM
  is tested as an assistant whose quotes are verified automatically, not as an oracle.
- **Realistic faults over dramatic ones.** A deny entry in a prefix-list keeps every session up and
  still breaks inter-site traffic; that is the kind of fault worth automating.

More in each chapter's "Design decisions" section.

## Challenges

Every real problem is in the [troubleshooting log](docs/troubleshooting-log.md) (17 entries). The ones
I learned most from:
- **An intermittent FRR crash** on OSPF border routers, isolated with a controlled A/B test over 30
  deployments to area-range summarization (2/15 crashes with it, 0/15 without).
- **A one-sided tunnel failure** that black-holed traffic, caught in a packet capture and fixed with BFD.
- **A stale MPLS label route** after a fault was reverted: every control-plane check passed while traffic
  looped, which led to a data-plane check of the backbone itself.
- **A Grafana p95 of 240 ms for a 100 ms delay,** explained by histogram bucket edges.
- **A bug that only a test could find:** a Python set's order changes between runs, so saved link-probe
  results could be read back under the wrong link name. It caused the strongest LLM's only miss; the
  offline replay test exposed it.
- **My own evaluation mistake:** the dev and test incidents shared seeds. I measured its effect (none
  visible) and disclosed it.

## What I learned

- "Ping works" is not proof: check the path (TTL), the size (MTU) and the forwarding plane, not just
  the sessions.
- One passing run proves nothing about an intermittent bug; measure a failure rate.
- Define "correct" before scoring and don't change it after seeing the results.
- Write the test that proves your headline number: mine found a bug the number was hiding.
- With the same evidence and prompt, a strong LLM nearly matched my rules (59/60 vs 60/60), a small hosted
  one reached 68% and an 8B model on my laptop 15%: the model, not the evidence, made the difference.
  Rules stay the first line for known faults; an LLM is worth it where no rule exists, and only with a
  grounding check.

## Quick start

Requirements: a Linux host or VM with Docker, containerlab, Python 3 and Go, and the kernel modules
`mpls_router`, `mpls_iptunnel`, `ip_gre` and `ipip` loaded ([ch. 01](docs/01-environment.md)).

Tested with: Ubuntu 26.04.1 LTS on ARM64 (aarch64, in a UTM VM on an M4 MacBook Air), Python 3.14.4,
Go 1.26.8, containerlab 0.82.0, Docker 29.1.3, FRRouting 10.6.2. Not yet tested on x86-64.

No lab needed for the tests: they replay the saved incidents.

```bash
python3 -m unittest discover -s tests -v
python3 diagnose/diagnose.py --replay diagnose/results/run-20261201-072503/evidence/20261201-080904-link-loss.json
```

To run the lab itself:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker build -t netlab/frr:10.6.2 images/frr
docker build -t netlab/host:latest images/host

./deploy.sh topology/netlab.yml                        # generate, deploy, validate
python3 validate/validate.py topology/netlab.yml       # validate again at any time

python3 faults/inject.py random --blind                # break something
python3 diagnose/diagnose.py                           # what broke, and where?
python3 faults/inject.py status --reveal               # was it right?
python3 faults/inject.py revert

bash monitoring/up.sh                                  # Prometheus :9090, Grafana :3000
python3 triage/triage.py --live --provider gemini --model gemini-4-hydrogen   # or --provider ollama
```

The Gemini provider reads its key from `GEMINI_API_KEY`; Ollama's address can be set with `OLLAMA_URL`.

## Repository layout

```text
topology/netlab.yml     single source of truth for the whole network
templates/              Jinja2 templates (FRR, dnsmasq) and the base daemons file
generate.py             renders configs, host scripts and the containerlab topology
deploy.sh               generate + deploy + validate (redeploys if a daemon crashed)
images/                 Dockerfiles for the router and host images
validate/               validator and expectations.yml (what the network should do)
faults/                 fault injector (12 types)
diagnose/               rule-based diagnoser, evaluation harness, results
monitoring/             exporter, Go probe, Prometheus and Grafana config
triage/                 LLM triage assistant, scorer, results
tools/                  crash-rate test and fault smoke test
tests/                  offline tests (replay of all saved incidents), run by .github/workflows/tests.yml
labs/00-starter/        the first hand-written two-router lab
docs/                   documentation, starting at docs/00-overview.md
```

## Documentation

Written for readers with CCNA-level basics (IP addressing and subnetting, switching and VLANs, static
routing, the idea of OSPF). Everything beyond that is explained where it is first used, with links to go
deeper, the real output I got, and what went wrong.

**Follow the build stage by stage:** chapters 02–13 each have a git tag with the code exactly as it was then,
for example `git checkout stage-06-mpls-backbone` (list them with `git tag -l "stage-*"`; return with
`git checkout main`).

0. [Overview](docs/00-overview.md)
1. [Environment](docs/01-environment.md)
2. [First OSPF lab](docs/02-first-ospf-lab.md)
3. [Site A: multi-area OSPF from YAML](docs/03-site-a-multi-area.md)
4. [VLANs, DHCP relay, DNS](docs/04-vlans-dhcp-dns.md)
5. [eBGP, prefix filtering, NAT](docs/05-ebgp-isp-nat.md)
6. [IS-IS + MPLS backbone](docs/06-mpls-backbone.md)
7. [Site B and the BGP-free core](docs/07-site-b-bgp-free-core.md)
8. [Backup tunnels and BFD](docs/08-tunnels-and-bfd.md)
9. [Automated validation](docs/09-validation.md)
10. [Fault injection](docs/10-fault-injection.md)
11. [The diagnoser and its evaluation](docs/11-diagnoser.md)
12. [Monitoring](docs/12-monitoring.md)
13. [LLM triage](docs/13-llm-triage.md)
- [Troubleshooting log](docs/troubleshooting-log.md) · [Glossary](docs/glossary.md) ·
  [Status and next steps](docs/STATUS.md)

## Licence

[MIT](LICENSE).

## How I built it

I built this with an AI assistant as a tutor and pair programmer: it explained
concepts, proposed code and reviewed my outputs. I ran every command, debugged every failure on my own
machine, and every number in this repository was measured on my lab. The LLM used *inside* the project
(chapter 13) is separate: Google Gemini models and a local model via Ollama.
