# 03 · Site A: multi-area OSPF, generated from one YAML file

## Goal

Build Site A's routing core — five routers across three OSPF areas, including a shared segment where a
real DR/BDR election happens — **without hand-writing any router configuration**. One YAML file
describes the network; a Python script renders every router's config from templates. This is the
"single source of truth" approach used in network automation.

## Concepts

### OSPF areas
Large OSPF networks are split into **areas** to keep each router's map small. **Area 0** is the
backbone; every other area must attach to it. Routers inside an area know its full detail; between
areas they exchange only summaries of reachable networks.

### ABR (Area Border Router)
A router with interfaces in more than one area. It translates one area's detail into **summary LSAs
(type 3)** for the others. Here, a-core1 joins areas 0 and 1, and a-core2 joins areas 0 and 2.

### Route summarization (`area … range`)
An ABR can condense many routes into one (for example `10.1.0.0/16`) so the rest of the network sees
a single tidy route. *(We later removed this — see "What went wrong".)*

### Shared segment and DR/BDR
When three or more routers share one Ethernet segment, OSPF elects a **DR** and a **BDR** (backup).
The highest **priority** wins (ties broken by router ID). Here a Linux **bridge** (`br-a0`) acts as the
switch joining three routers, with priorities 200, 100 and 1 to make the result predictable.

### Point-to-point links
On a link with only two routers, OSPF can skip the election entirely (`ip ospf network point-to-point`),
forming adjacency faster. Shown as `Full/-` (no DR).

### LSA types (what you see in `show ip ospf database`)
- **Type 1, Router LSA:** each router describes its own links.
- **Type 2, Network LSA:** the DR describes a shared segment.
- **Type 3, Summary LSA:** an ABR advertises networks from another area.

### Infrastructure as code: YAML + Jinja2
- **YAML** — a human-readable data format; here it describes routers, addresses, areas and links.
- **Jinja2** — a template language: a config file with blanks (`{{ value }}`) and loops (`{% for %}`).
- **`generate.py`** — reads the YAML, fills the templates, and writes one config folder per router plus
  the containerlab topology. Change the YAML, regenerate, redeploy.

**To go deeper:** RFC 2328 sections 3 (areas) and 12 (LSAs);
[Jinja2 template designer docs](https://jinja.palletsprojects.com/en/latest/templates/);
video searches *"OSPF multi-area ABR explained"*, *"OSPF LSA types"*, *"network automation Jinja2 YAML"*.
**Practice:** in Packet Tracer, build three routers in two areas and inspect `show ip ospf database`.

## Topology

```mermaid
flowchart TB
    aEdge["a-edge · 10.255.0.1 · priority 1"]
    brA0(["br-a0 shared segment · 10.0.0.0/24 · area 0"])
    aCore1["a-core1 · ABR 0/1 · priority 200 (DR)"]
    aCore2["a-core2 · ABR 0/2 · priority 100 (BDR)"]
    aAcc1["a-acc1 · area 1"]
    aAcc2["a-acc2 · area 2"]

    aEdge --- brA0
    brA0 --- aCore1
    brA0 --- aCore2
    aCore1 ---|"10.1.0.0/30 point-to-point"| aAcc1
    aCore2 ---|"10.2.0.0/30 point-to-point"| aAcc2
```

## What we did

**Source of truth (excerpt, `topology/netlab.yml`):**
```yaml
routers:
  a-core1:
    router_id: 10.255.0.2
    loopback_area: 0
    interfaces:
      eth1: {ip: 10.0.0.2/24, area: 0, priority: 200}
      eth2: {ip: 10.1.0.1/30, area: 1, p2p: true}
links:
  - ["a-core1:eth1", "br-a0"]
  - ["a-core1:eth2", "a-acc1:eth1"]
```

**Template (excerpt, `templates/frr.conf.j2`):**
```jinja
{% for ifname, i in r.interfaces.items() %}
interface {{ ifname }}
 ip address {{ i.ip }}
 ip ospf area {{ i.area }}
{% if i.get('p2p') %}
 ip ospf network point-to-point
{% endif %}
{% endfor %}
```

**Pipeline:**
```bash
python3 generate.py topology/netlab.yml   # renders build/netlab/<router>/frr.conf, daemons, lab.clab.yml
./deploy.sh topology/netlab.yml           # generate + create bridges + containerlab deploy
```
`deploy.sh` also creates the `br-a0` bridge on the VM and adds a firewall exception, because Docker's
default firewall would otherwise silently drop traffic crossing a host bridge — including OSPF hellos.

## Verification

```text
# a-edge's neighbors on the shared segment
10.255.0.2      200 Full/DR         ...
10.255.0.3      100 Full/Backup     ...

# a-core1's point-to-point neighbor
10.255.0.4        1 Full/-          ...
```
The election followed the YAML priorities exactly; the point-to-point link has no DR.

```text
# OSPF's own route table on a-edge (inter-area routes marked IA)
N IA 10.1.0.0/16   [20] area: 0.0.0.0  via 10.0.0.2
N IA 10.2.0.0/16   [20] area: 0.0.0.0  via 10.0.0.3
R    10.255.0.2    [10] area: 0.0.0.0, ABR
```
At this stage the ABRs were summarizing each area into one `/16`. A ping from a-acc1 (area 1) to
a-acc2's loopback (area 2) succeeded with `ttl=62`: the packet started at TTL 64 and crossed two routers
(both ABRs).

## What went wrong

**The summarization feature later turned out to trigger an intermittent FRR crash on the ABRs.**
After a controlled experiment (2 crashes in 15 deploys with summarization, 0 in 15 without), the
`area … range` lines were removed. ABRs still connect the areas and generate inter-area routes; they
just no longer condense them. Full story: [troubleshooting log](troubleshooting-log.md#9-intermittent-ospfd-crash-on-abrs--measured-and-isolated).

After the change, a-edge lists each inter-area network individually:
```text
N IA 10.1.0.0/30    [20]
N IA 10.1.10.0/24   [30]
N IA 10.1.20.0/24   [30]
N IA 10.2.0.0/30    [20]
N IA 10.2.30.0/24   [30]
```

## Lessons

- A single source of truth turns "configure 5 routers" into "edit one file". It also makes faults
  reproducible: the same YAML always yields the same network.
- Generate first, read the output, then deploy. Inspecting the rendered `frr.conf` catches template
  mistakes before they reach a router.
