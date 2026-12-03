#!/usr/bin/env python3
"""Rule-based diagnoser: from what the routers show, name the fault and where it is.

It never reads the fault injector's log. Its inputs are the design intent
(topology/netlab.yml) and live evidence collected from every node in parallel:
  - the validator's checks          symptoms: what is broken
  - OSPF router IDs, neighbor states who can no longer talk to whom
  - interface flags and MTUs        ip link
  - running configurations          compared line by line with the design intent
  - ping probes across every link   packet loss and latency, measured

Usage:
  python3 diagnose/diagnose.py [topology/netlab.yml] [--json] [--save FILE]
  python3 diagnose/diagnose.py --replay BUNDLE     re-run the rules on a saved evidence bundle, offline
"""
import argparse
import copy
import ipaddress
import itertools
import json
import re
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "validate"))
import validate as V  # noqa: E402  reuse the validator's collection, parsers and topology model

LINK_MTU = 9500        # containerlab's default MTU for lab links
PROBES = 20            # pings per link for the loss measurement
LOSS_MIN = 3           # lost probes (out of 20) that count as a lossy link
LATENCY_MS = 50        # average RTT across one link above this counts as degraded

WHY = {
    "ospf-area-mismatch": "OSPF neighbors must agree on the area of their shared link; hellos "
                          "from another area are discarded, so the adjacency times out.",
    "ospf-hello-mismatch": "OSPF neighbors must agree on hello and dead intervals; mismatched "
                           "hellos are discarded, so the adjacency times out.",
    "ospf-mtu-mismatch": "During database exchange OSPF compares interface MTUs and rejects a "
                         "neighbor's larger MTU, leaving the adjacency stuck in ExStart/Exchange.",
    "ospf-duplicate-router-id": "OSPF identifies routers by router ID; two routers sharing one "
                                "confuse neighbors and corrupt the link-state database.",
    "ospf-network-type-mismatch": "One side treats the link as point-to-point and the other as "
                                  "broadcast, so they describe it differently and SPF discards it.",
    "ospf-auth-mismatch": "Hellos from a side using a different authentication setting are "
                          "rejected, so the adjacency times out.",
    "bgp-filter-block": "The BGP session is up, but an inbound prefix-list entry rejects a route "
                        "the design expects to be accepted.",
    "bgp-wrong-remote-as": "The peer's OPEN message carries a different AS number than "
                           "configured, so the BGP session is refused.",
    "link-down": "The interface is administratively down, so nothing crosses this link.",
    "link-latency": "Packets on this link are delayed well beyond normal lab RTTs.",
    "link-loss": "A large share of packets on this link is dropped.",
    "ldp-disabled": "Without LDP on this backbone interface no label is exchanged with that "
                    "neighbor, so labelled customer traffic loses its path through the core.",
    "daemon-down": "A routing daemon is not running, so this router has stopped taking part "
                   "in that protocol.",
}


# ------------------------------------------------------------------ what to measure
def ip_of(topo, node, ifname):
    if node in topo.routers:
        i = topo.iface(node, ifname)
        return i["ip"].split("/")[0] if i and i.get("ip") else None
    host = topo.hosts.get(node, {})
    return host["ip"].split("/")[0] if host.get("ip") else None


def probe_pairs(topo):
    """One ping test per cabled link: from a router to the address at the other end."""
    pairs = []
    for (a, ai), (b, bi) in topo.p2p:
        for (x, xi), (y, yi) in (((a, ai), (b, bi)), ((b, bi), (a, ai))):
            if x in topo.routers and ip_of(topo, y, yi):
                pairs.append({"from": x, "ifname": xi, "to": y, "to_if": yi, "ip": ip_of(topo, y, yi),
                              "link": f"{a}:{ai}<->{b}:{bi}", "segment": None})
                break
    for seg, members in topo.segments.items():
        routers = [(n, i) for n, i in members if n in topo.routers]
        for x in range(len(routers)):
            n, i = routers[x]
            for m, j in routers[x + 1:]:          # router to router across the segment
                if ip_of(topo, m, j) and topo.iface(n, i):
                    pairs.append({"from": n, "ifname": i, "to": m, "to_if": j, "ip": ip_of(topo, m, j),
                                  "link": f"{n}:{i}<->{m}:{j}", "segment": seg})
            subnets = [ipaddress.ip_interface(v["ip"]).network
                       for k, v in topo.routers[n]["interfaces"].items()
                       if (k == i or k.startswith(i + ".")) and v.get("ip")]
            for h, j in members:                  # router to static host (through VLAN sub-interfaces)
                hip = ip_of(topo, h, j) if h in topo.hosts else None
                if hip and any(ipaddress.ip_address(hip) in s for s in subnets):
                    pairs.append({"from": n, "ifname": i, "to": h, "to_if": j, "ip": hip,
                                  "link": f"{n}:{i}<->{h}:{j}", "segment": seg})
    return pairs


def align_probes(topo, raw):
    """Return raw with its "probe|N" outputs renumbered to match probe_pairs(topo).

    Bundles saved before the segment order was made deterministic (see troubleshooting log,
    entry 17) may number the probes in a different order. Each output starts with
    "PING <address>", so the order the bundle used is the one whose targets all match."""
    targets = {}
    for k, v in raw.items():
        if k.startswith("probe|"):
            m = re.search(r"PING (\S+)", v)
            targets[int(k.split("|")[1])] = m.group(1) if m else None
    current = probe_pairs(topo)
    for order in itertools.permutations(topo.segments):
        t = copy.copy(topo)
        t.segments = {s: topo.segments[s] for s in order}
        pairs = probe_pairs(t)
        if len(pairs) == len(targets) and all(targets[i] in (None, p["ip"]) for i, p in enumerate(pairs)):
            new_index = {p["link"]: i for i, p in enumerate(current)}
            out = {k: v for k, v in raw.items() if not k.startswith("probe|")}
            for i, p in enumerate(pairs):
                out[f"probe|{new_index[p['link']]}"] = raw[f"probe|{i}"]
            return out
    raise ValueError("the bundle's probe outputs match no ordering of this topology's links")


def collect_evidence(topo):
    jobs = {}
    for name, r in topo.routers.items():
        jobs[(name, "config")] = (name, 'vtysh -c "show running-config"')
        jobs[(name, "link")] = (name, "ip -j link show")
        if r.get("loopback_area") is not None:
            jobs[(name, "ospf")] = (name, 'vtysh -c "show ip ospf"')
            jobs[(name, "ospf_nbr")] = (name, 'vtysh -c "show ip ospf neighbor"')
    for idx, pr in enumerate(probe_pairs(topo)):
        # 3 pings for RTT, then 20 single pings so that lost ones cost at most 1 s each
        jobs[("probe", idx)] = (pr["from"], f"ping -c 3 -W 1 {pr['ip']}; ok=0; for i in $(seq {PROBES}); do "
                                            f"ping -c 1 -W 1 {pr['ip']} >/dev/null 2>&1 && ok=$((ok+1)); done; "
                                            "echo REPLIES $ok")
    return V.collect(jobs, workers=32)


# ------------------------------------------------------------------ reading the evidence
def parse_config(text):
    """FRR running-config -> the parts the rules compare with the design intent."""
    cfg = {"interfaces": {}, "prefix_lists": set(), "remote_as": {}, "ldp_ifs": set()}
    current, in_ldp = None, False
    for line in text.splitlines():
        if line.startswith("interface "):
            current = line.split()[1]
            cfg["interfaces"][current] = []
            continue
        if line.startswith("mpls ldp"):
            in_ldp, current = True, None
            continue
        if line == "exit":                       # unindented exit closes a top-level block
            current, in_ldp = None, False
            continue
        if current and line.startswith(" "):
            cfg["interfaces"][current].append(line.strip())
        if in_ldp:
            m = re.match(r"^\s+interface (\S+)\s*$", line)
            if m:
                cfg["ldp_ifs"].add(m.group(1))
        m = re.match(r"^ip prefix-list (\S+) seq (\d+) (permit|deny) (.+?)\s*$", line)
        if m:
            cfg["prefix_lists"].add(m.groups())
        m = re.match(r"^\s*neighbor (\S+) remote-as (\S+)\s*$", line)
        if m:
            cfg["remote_as"][m.group(1)] = m.group(2)
    return cfg


def area_id(value):
    s = str(value)
    return int(ipaddress.ip_address(s)) if "." in s else int(s)


def links_json(data, node):
    return {l["ifname"]: l for l in (V.parse_json(data[(node, "link")][1]) or [])}


def neighbor_view(topo, data, culprit, ifname):
    """How the routers across culprit:ifname see it in their OSPF neighbor tables."""
    out = []
    rid = topo.routers[culprit]["router_id"]
    for node, peer, pif, _ in topo.ospf_adjacencies():
        if node == culprit and pif == ifname:
            nbrs = V.parse_ospf_neighbors(data.get((peer, "ospf_nbr"), (1, ""))[1])
            peer_if = next((i for n, p, i, _ in topo.ospf_adjacencies() if n == peer and p == culprit), "?")
            state = nbrs.get((rid, peer_if))
            out.append(f"{peer} sees {culprit} on {peer_if} as {state}" if state
                       else f"{peer} has no OSPF neighbor {rid} ({culprit}) on {peer_if}")
    return out


# ------------------------------------------------------------------ the rules
def finding(fault, location, evidence):
    return {"fault": fault, "location": location, "evidence": evidence, "why": WHY.get(fault, "")}


def rule_ospf_interfaces(topo, data, cfgs, out):
    for node, r in topo.routers.items():
        for ifname, intent in r.get("interfaces", {}).items():
            if intent.get("area") is None:
                continue
            lines = cfgs[node]["interfaces"].get(ifname, [])
            loc, view = f"{node}:{ifname}", neighbor_view(topo, data, node, ifname)
            areas = [l.split()[-1] for l in lines if l.startswith("ip ospf area")]
            if areas and area_id(areas[0]) != area_id(intent["area"]):
                out.append(finding("ospf-area-mismatch", loc,
                                   [f"running config: 'ip ospf area {areas[0]}' (design: area {intent['area']})"] + view))
            timers = [l for l in lines if l.startswith(("ip ospf hello-interval", "ip ospf dead-interval"))]
            if timers:
                out.append(finding("ospf-hello-mismatch", loc,
                                   [f"running config: '{t}' (design: defaults, 10 s / 40 s)" for t in timers] + view))
            p2p_now = "ip ospf network point-to-point" in lines
            if bool(intent.get("p2p")) != p2p_now:
                now = "point-to-point" if p2p_now else "broadcast (default)"
                want = "point-to-point" if intent.get("p2p") else "broadcast"
                out.append(finding("ospf-network-type-mismatch", loc,
                                   [f"running config: network type {now} (design: {want})"] + view))
            auth = [l for l in lines if l.startswith(("ip ospf authentication", "ip ospf message-digest-key"))]
            if auth:
                out.append(finding("ospf-auth-mismatch", loc,
                                   [f"running config: '{re.sub(r'md5 .*', 'md5 <key>', a)}' (design: no authentication)"
                                    for a in auth] + view))


def rule_router_ids(topo, data, cfgs, out):
    owners = {r["router_id"]: n for n, r in topo.routers.items()}
    for node, r in topo.routers.items():
        if (node, "ospf") not in data:
            continue
        m = re.search(r"Router ID: (\S+)", data[(node, "ospf")][1])
        if m and m.group(1) != r["router_id"]:
            victim = owners.get(m.group(1))
            evidence = [f"'show ip ospf' on {node} reports Router ID {m.group(1)} (design: {r['router_id']})"]
            if victim:
                evidence.append(f"{m.group(1)} is the design router ID of {victim}: two routers now share it")
            for n, peer, i, _ in topo.ospf_adjacencies():
                if n == node:
                    nbrs = V.parse_ospf_neighbors(data.get((peer, "ospf_nbr"), (1, ""))[1])
                    seen = [rid for (rid, pif) in nbrs if rid == m.group(1)]
                    if seen:
                        evidence.append(f"{peer} lists neighbor {m.group(1)} where it expects {node} ({r['router_id']})")
            out.append(finding("ospf-duplicate-router-id",
                               f"{node}=id-of-{victim}" if victim else f"{node}=id-{m.group(1)}", evidence))


def rule_links(topo, data, cfgs, out):
    for node, ifname in [e for pair in topo.p2p for e in pair] + [m for ms in topo.segments.values() for m in ms]:
        if node not in topo.routers:
            continue
        link = links_json(data, node).get(ifname)
        if not link:
            continue
        if "UP" not in link.get("flags", []):
            out.append(finding("link-down", f"{node}:{ifname}",
                               [f"{node} {ifname} is administratively down (flags {','.join(link.get('flags', []))})"]))
        if link.get("mtu") != LINK_MTU:
            fault = "ospf-mtu-mismatch" if topo.ospf_if(node, ifname) else "mtu-mismatch"
            out.append(finding(fault, f"{node}:{ifname}",
                               [f"{node} {ifname} MTU is {link.get('mtu')} (design: {LINK_MTU}, as on the other end)"]
                               + neighbor_view(topo, data, node, ifname)))


def rule_bgp(topo, data, cfgs, out):
    for node, r in topo.routers.items():
        if not r.get("bgp"):
            continue
        cfg = cfgs[node]
        for nb in r["bgp"]["neighbors"]:
            running = cfg["remote_as"].get(nb["ip"])
            if running and running != str(nb["asn"]):
                out.append(finding("bgp-wrong-remote-as", f"{node}>{nb['ip']}({nb['desc']})",
                                   [f"running config: 'neighbor {nb['ip']} remote-as {running}' "
                                    f"(design: AS {nb['asn']}, {nb['desc']})"]))
        intent = {(pl, str((k + 1) * 10), e.split(" ", 1)[0], e.split(" ", 1)[1])
                  for pl, entries in r.get("prefix_lists", {}).items() for k, e in enumerate(entries)}
        for pl, seq, action, prefix in sorted(cfg["prefix_lists"] - intent):
            if action == "deny":
                out.append(finding("bgp-filter-block", f"{node}:{pl}:{prefix.replace(' ', '_')}",
                                   [f"running config: 'ip prefix-list {pl} seq {seq} deny {prefix}' is not in the design",
                                    f"prefix-list {pl} is used by an inbound route-map on {node}"]))


def rule_ldp(topo, data, cfgs, out):
    for node, r in topo.routers.items():
        if not r.get("ldp"):
            continue
        for ifname, intent in r["interfaces"].items():
            if intent.get("isis_metric") is not None and ifname not in cfgs[node]["ldp_ifs"]:
                out.append(finding("ldp-disabled", f"{node}:{ifname}",
                                   [f"running config: {ifname} is missing under 'mpls ldp / address-family ipv4' "
                                    f"(design: LDP on every backbone link)"]))


def rule_probes(topo, data, cfgs, out):
    bad = {"link-loss": [], "link-latency": []}
    for idx, pr in enumerate(probe_pairs(topo)):
        text = data[("probe", idx)][1]
        m = re.search(r"REPLIES (\d+)", text)
        replies = int(m.group(1)) if m else 0
        rtt = re.search(r"min/avg/max = [\d.]+/([\d.]+)/", text)
        avg = float(rtt.group(1)) if rtt else None
        desc = (f"{pr['from']} -> {pr['to']} ({pr['ip']}) over {pr['ifname']}: {replies}/{PROBES} replies"
                + (f", avg RTT {avg:.1f} ms" if avg is not None else ""))
        if LOSS_MIN <= PROBES - replies < PROBES:  # all lost means an outage, which other rules explain
            bad["link-loss"].append((pr, desc))
        if avg is not None and avg > LATENCY_MS:
            bad["link-latency"].append((pr, desc))
    for fault, hits in bad.items():
        for loc, descs in localise(hits).items():
            out.append(finding(fault, loc, descs))


def localise(hits):
    """Point-to-point: name the link. Shared segment: name the member common to every bad pair."""
    out = {}
    by_seg = {}
    for pr, desc in hits:
        if pr["segment"]:
            by_seg.setdefault(pr["segment"], []).append((pr, desc))
        else:
            out[pr["link"]] = [desc]
    for seg, items in by_seg.items():
        common = None
        for pr, _ in items:
            ends = {f"{pr['from']}:{pr['ifname']}", f"{pr['to']}:{pr['to_if']}"}
            common = ends if common is None else common & ends
        loc = sorted(common)[0] if common and len(common) == 1 else items[0][0]["link"]
        out[loc] = [d for _, d in items]
    return out


RULES = [rule_router_ids, rule_ospf_interfaces, rule_bgp, rule_ldp, rule_links, rule_probes]


# ------------------------------------------------------------------ driver
def diagnose(topo, expect):
    start = time.time()
    rep, vdata, _ = V.validate_once(topo, expect, V.CATEGORIES)
    data = collect_evidence(topo)
    cfgs = {n: parse_config(data[(n, "config")][1]) for n in topo.routers}
    findings = []
    for rule in RULES:
        rule(topo, data, cfgs, findings)
    for item in rep.items:  # daemons the validator found missing
        if item["category"] == "daemons" and item["status"] == "FAIL" and item["check"] != "container reachable":
            findings.append(finding("daemon-down", item["node"], [f"validator: {item['check']}: {item['detail']}"]))
    symptoms = [f"{i['node']}: {i['check']}: {i['detail']}" for i in rep.items if i["status"] == "FAIL"]
    verdict = "fault" if findings else ("unknown" if symptoms else "healthy")
    result = {"verdict": verdict, "diagnosis": findings[0] if findings else None,
              "other_findings": findings[1:], "symptoms": symptoms, "elapsed_s": round(time.time() - start, 1)}
    raw = {"|".join(map(str, k)): v[1] for k, v in {**vdata, **data}.items()}
    return result, raw


def replay(topo, bundle):
    """Run the six rules on a saved evidence bundle instead of the live lab (no lab needed).

    The validator's symptoms are taken from the bundle as recorded; its daemon check is not
    re-run, since that needs the live report."""
    start = time.time()
    raw = align_probes(topo, bundle["raw"])
    data = {tuple(int(p) if p.isdigit() else p for p in k.split("|")): (None, v) for k, v in raw.items()}
    cfgs = {n: parse_config(data[(n, "config")][1]) for n in topo.routers}
    findings = []
    for rule in RULES:
        rule(topo, data, cfgs, findings)
    symptoms = bundle["result"]["symptoms"]
    verdict = "fault" if findings else ("unknown" if symptoms else "healthy")
    return {"verdict": verdict, "diagnosis": findings[0] if findings else None,
            "other_findings": findings[1:], "symptoms": symptoms, "elapsed_s": round(time.time() - start, 1)}


def print_result(r):
    print(f"Symptoms: {len(r['symptoms'])} failing validator checks")
    for s in r["symptoms"][:12]:
        print(f"   {s}")
    if len(r["symptoms"]) > 12:
        print(f"   ... and {len(r['symptoms']) - 12} more")
    d = r["diagnosis"]
    if not d:
        print("\nDiagnosis: " + ("network healthy" if r["verdict"] == "healthy"
                                 else "UNKNOWN: symptoms present, but no rule explains them"))
    else:
        print(f"\nDiagnosis: {d['fault']} at {d['location']}")
        for e in d["evidence"]:
            print(f"   evidence: {e}")
        print(f"   why it breaks things: {d['why']}")
    for o in r["other_findings"]:
        print(f"Also found: {o['fault']} at {o['location']}")
    print(f"\n(diagnosed in {r['elapsed_s']} s)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("topology", nargs="?", default=str(ROOT / "topology" / "netlab.yml"))
    ap.add_argument("--expect", default=str(ROOT / "validate" / "expectations.yml"))
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--save", help="write the result plus every raw command output (the evidence bundle)")
    ap.add_argument("--replay", metavar="BUNDLE", help="diagnose a saved evidence bundle instead of the live lab")
    args = ap.parse_args()

    topo = V.Topology(yaml.safe_load(Path(args.topology).read_text()))
    if args.replay:
        result = replay(topo, json.loads(Path(args.replay).read_text()))
        if args.json:
            print(json.dumps(result, indent=1))
        else:
            print_result(result)
        return
    expect = yaml.safe_load(Path(args.expect).read_text()) or {}
    result, raw = diagnose(topo, expect)
    if args.save:
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        Path(args.save).write_text(json.dumps({"result": result, "raw": raw}, indent=1))
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print_result(result)


if __name__ == "__main__":
    main()
