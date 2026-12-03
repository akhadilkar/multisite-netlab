# Glossary

Plain-English definitions of every term used in these docs, alphabetically.

| Term | Meaning |
|---|---|
| **ABR** (Area Border Router) | An OSPF router with interfaces in more than one area; it passes summaries of one area's networks to the others. |
| **Accuracy** | Correct answers divided by total cases, with "correct" defined before scoring. |
| **Active probe** | A program that sends its own test traffic and measures what comes back. |
| **Adjacency** | A fully established relationship between two routing-protocol neighbors (in OSPF, state `Full`). |
| **Administrative distance** | How much a router trusts a route *source* (lower wins): connected 0, static 1, eBGP 20, OSPF 110, IS-IS 115. |
| **Aggregate** | One summary route covering many smaller ones, e.g. `10.0.0.0/12`. |
| **AS** (Autonomous System) | A network under one organisation's control, identified by a number. |
| **ASBR** | A router that injects routes from outside OSPF (here: the internet default route). |
| **AS_PATH** | The list of ASes a BGP route has crossed; used for loop prevention and path choice. |
| **BFD** | Bidirectional Forwarding Detection: a very fast hello protocol that detects a dead path in about a second and tells BGP. |
| **BGP** | Border Gateway Protocol: exchanges reachability between networks; the protocol of the internet. |
| **Bogon** | An address range that should never appear in public routing (private or reserved space). |
| **Bridge (Linux)** | A software Ethernet switch inside the Linux kernel. |
| **Chaos engineering** | Breaking a system on purpose to learn how it fails before a real outage does it for you. |
| **CI (continuous integration)** | Running a project's tests automatically on every push, here with GitHub Actions. |
| **Container** | A lightweight isolated compartment in Linux with its own network stack; each router here is one. |
| **containerlab** | Tool that builds a network of containers from a YAML topology file. |
| **Control plane / data plane** | The routers' conversations about paths / the actual forwarding of packets. |
| **Convergence** | The moment all routers agree on the network's state after a change. |
| **Counter / gauge / histogram** | Prometheus metric types: only goes up / goes up and down / counts values into buckets. |
| **Dead interval** | How long an OSPF router waits without hellos before declaring a neighbor dead (default 40 s). |
| **Default route** | `0.0.0.0/0`: "send anything I don't know about here". |
| **Dev set / test set** | Incidents used to tune a method / incidents kept aside to report its result honestly. |
| **DHCP** | Protocol that hands hosts an IP address, gateway and DNS server automatically. |
| **DHCP relay** | A router function that forwards DHCP broadcasts to a server on another network. |
| **DNS** | Translates names into IP addresses. |
| **DR / BDR** | Designated Router and its backup: elected on a shared OSPF segment to reduce chatter. |
| **E1 / E2** | OSPF external route types; E2 keeps a flat cost, E1 adds the internal path cost. |
| **eBGP / iBGP** | BGP between different ASes / within one AS. |
| **ECMP** | Equal-Cost Multi-Path: load-balancing across several equally good paths. |
| **Evidence bundle** | All raw command output from one incident, saved as JSON so it can be re-analysed later. |
| **Exporter** | A program that exposes metrics over HTTP for Prometheus to scrape. |
| **FRR** (FRRouting) | Open-source routing software suite used for every router in this lab. |
| **Grafana** | A dashboard tool that graphs data from sources such as Prometheus. |
| **GRE** | Generic Routing Encapsulation: a tunnel protocol that can carry many protocol types. |
| **Ground truth** | The known correct answer, here the fault injector's log. |
| **Grounding** | Checking that an AI's quoted evidence really appears in the input it was given. |
| **Hallucination** | Confident, fluent output from a language model that is not supported by its input. |
| **Hash randomisation** | Python changes the order of a set of strings from one run to the next, on purpose; code must not depend on it. |
| **Hello** | A small periodic packet routers send to discover and monitor neighbors. |
| **Hold timer** | How long BGP waits without messages before declaring a neighbor dead (default 180 s). |
| **Intent-based validation** | Checking a running network against a description of what it should be. |
| **IP-in-IP** | The simplest tunnel: an IPv4 packet inside another IPv4 packet. |
| **IS-IS** | A link-state routing protocol favoured by providers; runs directly over Ethernet. |
| **Jinja2** | A template language: text with blanks and loops, filled from data. |
| **Kernel module** | A loadable piece of the Linux kernel (e.g. MPLS, GRE support). |
| **Label (MPLS)** | A short number attached to a packet so routers can forward without an IP lookup. |
| **LDP** | Label Distribution Protocol: neighbors agree which MPLS label means which destination. |
| **LFIB** | Label forwarding table: incoming label → action → next hop. |
| **Link-state protocol** | A protocol (OSPF, IS-IS) where every router builds a full map, then computes shortest paths. |
| **LLM** | Large language model: software that writes text by predicting one token at a time. |
| **Local preference** | A BGP attribute: how much *this* AS prefers an exit (higher wins); compared before AS-path length. |
| **Loopback** | A virtual interface that never goes down; used as a router's stable identity. |
| **LSA** | Link-State Advertisement: one piece of OSPF's map (types 1, 2, 3, 5 used here). |
| **LSP** | Label-Switched Path: the route a labelled packet follows through an MPLS network. |
| **Management network** | containerlab's side channel (`172.20.20.0/24`, `eth0`) for administering containers; not part of the lab. |
| **Metric / cost** | A protocol's measure of path length; lower is better. |
| **MPLS** | Multiprotocol Label Switching: forwarding by labels instead of IP lookups. |
| **MTU** | Maximum packet size an interface carries; tunnels reduce it by their header size. |
| **NAT (SNAT)** | Network Address Translation: rewriting private source addresses to a public one. |
| **NET** | An IS-IS router address, e.g. `49.0001.0101.0000.0001.00`. |
| **next-hop-self** | A BGP setting: advertise routes with yourself as the next hop. |
| **Ollama** | A tool for running language models locally on your own machine. |
| **OSPF** | Open Shortest Path First: a link-state routing protocol used inside organisations. |
| **OSPF area** | A section of an OSPF network; area 0 is the backbone. |
| **Overfitting** | Tuning a method so closely to the cases you can see that its score stops predicting new ones. |
| **P / PE router** | Provider core router (label switching only) / Provider Edge router (talks to customers). |
| **p95** | The 95th percentile: 95% of values are below it. |
| **Passive interface** | Advertised by the routing protocol, but no hellos sent (no routers there). |
| **PHP** | Penultimate Hop Popping: the label is removed one hop before the destination. |
| **Point-to-point (OSPF)** | Network type for two-router links; no DR election. |
| **Prefix** | An address range, written like `10.1.0.0/16`. |
| **Prefix-list** | A filter matching routes by address range. |
| **Prometheus** | A time-series database that regularly pulls (scrapes) metrics from programs. |
| **Regression test** | A test that checks a bug, once fixed, never comes back. |
| **Replay** | Re-running an analysis on saved evidence instead of a live system. |
| **Route-map** | A policy that matches routes and permits, denies or modifies them. |
| **Router ID** | A router's unique identity within a routing protocol (here, its loopback address). |
| **Router-on-a-stick** | One router routing between VLANs over a single trunk, using sub-interfaces. |
| **Seed** | A number that makes "random" choices repeatable. |
| **SPF** | Shortest Path First: the Dijkstra calculation link-state protocols run. |
| **Sub-interface** | A logical interface on a physical port, e.g. `eth2.10` for VLAN 10. |
| **Summarization** | Advertising one route that covers several smaller ones. |
| **tc netem** | Linux tool to add delay, loss or jitter to an interface (used for fault injection later). |
| **Temperature** | A setting for how much randomness a language model uses; 0 means always pick the most likely token. |
| **Token** | The unit a language model reads and writes: roughly three quarters of an English word. |
| **TTL** | Time To Live: decremented by each router; reveals how many hops a packet crossed. |
| **Tunnel** | A packet carried inside another packet, making two distant routers appear directly connected. |
| **veth pair** | A virtual Ethernet cable with one end in each container. |
| **VLAN** | Virtual LAN: one physical switch split into isolated networks, identified by a tag. |
| **VM** | Virtual machine: a complete computer emulated in software. |
| **vtysh** | FRR's command-line shell. |
| **watchfrr** | FRR's supervisor process that restarts crashed daemons. |
| **YAML** | A human-readable data format; used here as the single source of truth. |
