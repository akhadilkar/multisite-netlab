# 04 · VLANs, DHCP relay and DNS

## Goal

Complete Site A's access layer: hosts on separate **VLANs** behind one switch, hosts receiving their
addresses **automatically via DHCP** (including across a router, via **DHCP relay**), and **DNS** so
devices can be reached by name.

## Concepts

### VLAN (Virtual LAN, IEEE 802.1Q)
One physical switch split into several isolated networks. Each Ethernet frame carries a small **tag**
with its VLAN number.
- **Access port:** belongs to one VLAN; frames are untagged, so the host never knows VLANs exist.
- **Trunk port:** carries several VLANs, each frame tagged.

### Router-on-a-stick
A router connected to a switch by a single trunk, with one **sub-interface** per VLAN
(`eth2.10`, `eth2.20`). It routes between VLANs over that one cable.

### DHCP and "DORA"
A new host has no address, so it broadcasts a request. The exchange is **Discover → Offer → Request →
Acknowledge**. The server hands out an address, a gateway and a DNS server.

### DHCP relay
Routers never forward broadcasts. A **relay** on the router catches the broadcast on one VLAN and
forwards it as a normal (unicast) packet to a DHCP server elsewhere — here, from VLAN 10 to the server
in VLAN 20.

### DNS
Translates names (`h2.site-a.lab`) into addresses. My DNS server, `dnsmasq`, also learns names
automatically from DHCP clients.

### Passive interface
OSPF advertises the subnet but sends no hellos on host-facing interfaces — no routers live there.

**To go deeper:** [RFC 2131 (DHCP)](https://www.rfc-editor.org/rfc/rfc2131),
[RFC 1034 (DNS concepts)](https://www.rfc-editor.org/rfc/rfc1034), IEEE 802.1Q;
[dnsmasq documentation](https://thekelleys.org.uk/dnsmasq/doc.html);
video searches *"VLAN trunk access port explained"*, *"router on a stick"*, *"DHCP DORA process"*.
**Practice:** Packet Tracer router-on-a-stick with `ip helper-address` (Cisco's DHCP relay); capture a
DHCP exchange in Wireshark and identify the four DORA messages.

## Topology

```mermaid
flowchart TB
    aAcc1["a-acc1 · router-on-a-stick<br/>eth2.10 = 10.1.10.1 · eth2.20 = 10.1.20.1<br/>DHCP relay on VLAN 10"]
    brA1(["br-a1 · VLAN-aware switch"])
    h1["h1 · VLAN 10 · DHCP (via relay)"]
    h2["h2 · VLAN 20 · DHCP (direct)"]
    dns[("dns-a · VLAN 20 · 10.1.20.10<br/>DHCP + DNS server")]
    aAcc2["a-acc2"]
    h3["h3 · static 10.2.30.10"]

    aAcc1 ===|"trunk: VLANs 10, 20"| brA1
    brA1 ---|"access VLAN 10"| h1
    brA1 ---|"access VLAN 20"| h2
    brA1 ---|"access VLAN 20"| dns
    aAcc1 -.->|"relayed DHCP"| dns
    aAcc2 ---|"10.2.30.0/24"| h3
```

## What I built

- **Custom images** (`images/frr/Dockerfile`, `images/host/Dockerfile`): the router image gained
  `dnsmasq` (for relay), full `iproute2` and `tcpdump`; the host image is a small Alpine Linux with
  `dig`, `ping`, `tcpdump` and `dnsmasq`.
- **YAML** gained `bridges` with per-port VLAN modes, a `hosts` section, sub-interfaces and `dhcp_relay`.
- **`templates/dnsmasq.conf.j2`** renders one DHCP pool per VLAN (each with its own gateway) and DNS
  records for every router and static host.
- **Generated scripts:** `pre-deploy.sh` creates the bridges (one with VLAN filtering);
  `post-deploy.sh` assigns VLANs to switch ports, then starts services **in order** —
  DHCP server, then relay, then clients. A client that asks before the server exists gets no answer.

## Verification (final)

```text
h1:  inet 10.1.10.172/24     ← got an address through the relay
h2:  inet 10.1.20.138/24     ← got an address directly
dig h2.site-a.lab → 10.1.20.146   (after the DNS fix below)

h3 → h1:  64 bytes ... ttl=60
traceroute: 10.2.30.1 → 10.2.0.1 → 10.0.0.2 → 10.1.0.2 → 10.1.10.128
```
The traceroute is the textbook path: area 2 → area 0 → area 1, through a-acc2, a-core2, a-core1 and
a-acc1. `ttl=60` confirms four router hops.

## What went wrong

1. **A false positive.** DNS resolved hosts to their **management** addresses (`172.20.20.x`), and an
   h3 → h1 ping "succeeded" over containerlab's management side-channel instead of the lab network.
   The giveaway was **`ttl=64`** — zero router hops on a path that should cross four.
   Fix: `no-hosts` in the dnsmasq config. ([log](troubleshooting-log.md#4-a-false-positive-dns-returned-management-addresses))
2. **Area 2 couldn't reach area 1.** Bottom-up checks showed a-core1 seeing only two of three expected
   neighbors; a-core2's `ospfd` had **crashed** (FRR 10.7.1). The router silently sent traffic out its
   management default route instead of failing visibly. ([log](troubleshooting-log.md#5-ospfd-crash-loop-on-a-core2-frr-1071))

## Lessons

- **"Ping works" is not proof.** Validation must also check *how* traffic got there (TTL / traceroute),
  that every routing process is running, and that adjacencies are Full.
- Hidden escape routes (like a management default route) turn clear failures into confusing ones.
  They were removed from all routers in the next stage.
