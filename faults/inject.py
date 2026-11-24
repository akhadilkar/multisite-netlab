#!/usr/bin/env python3
"""Fault injector: break the lab in one of 12 realistic ways, and record exactly what broke.

Every injection is appended to faults/log.jsonl. That log is the ground truth the
diagnoser and the LLM assistant are scored against later; neither of them ever reads it.
Only one fault is active at a time; its undo steps are kept in faults/active.json.

Usage:
  python3 faults/inject.py list                         fault types and their target counts
  python3 faults/inject.py targets FAULT                every place FAULT can be injected
  python3 faults/inject.py inject FAULT [--target LABEL] [--seed N] [--blind]
  python3 faults/inject.py random [--seed N] [--blind]  random fault type, random target
  python3 faults/inject.py status [--reveal]            what is injected right now
  python3 faults/inject.py revert                       undo the active fault
"""
import argparse
import json
import random
import subprocess
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "validate"))
from validate import Topology  # noqa: E402  the same reading of the YAML as the validator

STATE = ROOT / "faults" / "active.json"
LOG = ROOT / "faults" / "log.jsonl"
LINK_MTU = 9500         # containerlab's default MTU for lab links
BACKUP_METRIC = 100     # IS-IS links at or above this metric are idle backups
WRONG_ASN = 64512       # an AS number no router in the lab uses
NOISE = ("Configuration applied with notes", "No changes found")


# ------------------------------------------------------------------ command builders
def conf(node, *lines):
    """vtysh configuration commands, applied in order inside 'configure terminal'."""
    argv = ["docker", "exec", node, "vtysh", "-c", "configure terminal"]
    for line in lines:
        argv += ["-c", line]
    return argv


def exe(node, command):
    """One vtysh exec-mode command, e.g. a 'clear ...'."""
    return ["docker", "exec", node, "vtysh", "-c", command]


def shell(node, *args):
    return ["docker", "exec", node, *args]


def target(node, label, inject, revert):
    return {"node": node, "label": label, "inject": inject, "revert": revert}


# ------------------------------------------------------------------ where faults can go
def ospf_ifaces(topo, p2p_only=False):
    """(router, interface) for every interface with an expected OSPF adjacency."""
    seen = {}
    for node, _, ifname, shared in topo.ospf_adjacencies():
        seen[(node, ifname)] = shared
    return [k for k, shared in seen.items() if not (p2p_only and shared)]


def ospf_domains(topo):
    """Groups of routers connected by OSPF adjacencies (Site A, Site B)."""
    groups = []
    for node, peer, _, _ in topo.ospf_adjacencies():
        hit = [g for g in groups if node in g or peer in g]
        merged = set().union(*hit) | {node, peer} if hit else {node, peer}
        groups = [g for g in groups if g not in hit] + [merged]
    return [sorted(g) for g in groups]


def router_ifaces(topo, active_only=False):
    """Every router interface that is cabled to something; optionally skip idle backups."""
    ends = [e for pair in topo.p2p for e in pair] + [m for ms in topo.segments.values() for m in ms]
    out = []
    for node, ifname in ends:
        if node not in topo.routers:
            continue
        if active_only and (topo.iface(node, ifname) or {}).get("isis_metric", 0) >= BACKUP_METRIC:
            continue
        out.append((node, ifname))
    return out


def inbound_prefix_lists(topo):
    """(router, prefix-list, permitted prefix) for every list guarding an inbound BGP policy."""
    out = []
    for node, r in topo.routers.items():
        maps = r.get("route_maps", {})
        used = {maps[n["rm_in"]].get("match_prefix_list")
                for n in r.get("bgp", {}).get("neighbors", []) if n.get("rm_in") in maps}
        for pl in sorted(p for p in used if p):
            for entry in r["prefix_lists"][pl]:
                if entry.startswith("permit "):
                    out.append((node, pl, entry.split(" ", 1)[1]))
    return out


# ------------------------------------------------------------------ the 12 faults
FAULTS = {}


def fault(name, layer, description):
    def register(build):
        FAULTS[name] = {"layer": layer, "description": description, "build": build}
        return build
    return register


@fault("ospf-area-mismatch", "OSPF", "one side of an adjacency moved into area 99")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [conf(n, f"interface {i}", "no ip ospf area", "ip ospf area 99")],
                   [conf(n, f"interface {i}", "no ip ospf area", f"ip ospf area {topo.iface(n, i)['area']}")])
            for n, i in ospf_ifaces(topo)]


@fault("ospf-hello-mismatch", "OSPF", "hello interval 5 s (dead 20 s) on one side; neighbors use 10/40")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [conf(n, f"interface {i}", "ip ospf hello-interval 5")],
                   [conf(n, f"interface {i}", "no ip ospf hello-interval", "no ip ospf dead-interval")])
            for n, i in ospf_ifaces(topo)]


@fault("ospf-mtu-mismatch", "OSPF", "interface MTU lowered to 1400 on one side; database exchange stalls")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [shell(n, "ip", "link", "set", "dev", i, "mtu", "1400"), exe(n, f"clear ip ospf interface {i}")],
                   [shell(n, "ip", "link", "set", "dev", i, "mtu", str(LINK_MTU)), exe(n, f"clear ip ospf interface {i}")])
            for n, i in ospf_ifaces(topo)]


@fault("ospf-duplicate-router-id", "OSPF", "a router takes another router's OSPF router ID")
def _(topo):
    out = []
    for domain in ospf_domains(topo):
        for n in domain:
            for victim in domain:
                if victim == n:
                    continue
                vid, own = topo.routers[victim]["router_id"], topo.routers[n]["router_id"]
                out.append(target(n, f"{n}=id-of-{victim}",
                                  [conf(n, "router ospf", f"ospf router-id {vid}"), exe(n, "clear ip ospf process")],
                                  [conf(n, "router ospf", f"ospf router-id {own}"), exe(n, "clear ip ospf process")]))
    return out


@fault("ospf-network-type-mismatch", "OSPF", "one side of a point-to-point link switched to broadcast")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [conf(n, f"interface {i}", "no ip ospf network point-to-point"), exe(n, f"clear ip ospf interface {i}")],
                   [conf(n, f"interface {i}", "ip ospf network point-to-point"), exe(n, f"clear ip ospf interface {i}")])
            for n, i in ospf_ifaces(topo, p2p_only=True)]


@fault("ospf-auth-mismatch", "OSPF", "MD5 authentication enabled on one side only")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [conf(n, f"interface {i}", "ip ospf authentication message-digest",
                         "ip ospf message-digest-key 1 md5 netlab-fault")],
                   [conf(n, f"interface {i}", "no ip ospf message-digest-key 1", "no ip ospf authentication")])
            for n, i in ospf_ifaces(topo)]


@fault("bgp-filter-block", "BGP", "an inbound prefix-list entry now denies a route that should be accepted")
def _(topo):
    return [target(n, f"{n}:{pl}:{prefix.replace(' ', '_')}",
                   [conf(n, f"ip prefix-list {pl} seq 1 deny {prefix}"), exe(n, "clear bgp ipv4 unicast * soft in")],
                   [conf(n, f"no ip prefix-list {pl} seq 1 deny {prefix}"), exe(n, "clear bgp ipv4 unicast * soft in")])
            for n, pl, prefix in inbound_prefix_lists(topo)]


@fault("bgp-wrong-remote-as", "BGP", f"an eBGP neighbor's remote AS set to {WRONG_ASN}")
def _(topo):
    out = []
    for n, r in topo.routers.items():
        asn = r.get("bgp", {}).get("asn")
        for nb in r.get("bgp", {}).get("neighbors", []):
            if nb["asn"] != asn:  # eBGP only; changing an iBGP peer's type would rewrite its policy
                out.append(target(n, f"{n}>{nb['ip']}({nb['desc']})",
                                  [conf(n, f"router bgp {asn}", f"neighbor {nb['ip']} remote-as {WRONG_ASN}")],
                                  [conf(n, f"router bgp {asn}", f"neighbor {nb['ip']} remote-as {nb['asn']}")]))
    return out


@fault("link-down", "physical", "an interface administratively shut down")
def _(topo):
    return [target(n, f"{n}:{i}", [shell(n, "ip", "link", "set", "dev", i, "down")],
                   [shell(n, "ip", "link", "set", "dev", i, "up")])
            for n, i in router_ifaces(topo)]


@fault("link-latency", "physical", "100 ms of delay added to an interface (tc netem)")
def _(topo):
    return [target(n, f"{n}:{i}", [shell(n, "tc", "qdisc", "add", "dev", i, "root", "netem", "delay", "100ms")],
                   [shell(n, "tc", "qdisc", "del", "dev", i, "root")])
            for n, i in router_ifaces(topo, active_only=True)]


@fault("link-loss", "physical", "40% packet loss added to an interface (tc netem)")
def _(topo):
    return [target(n, f"{n}:{i}", [shell(n, "tc", "qdisc", "add", "dev", i, "root", "netem", "loss", "40%")],
                   [shell(n, "tc", "qdisc", "del", "dev", i, "root")])
            for n, i in router_ifaces(topo, active_only=True)]


@fault("ldp-disabled", "MPLS", "LDP switched off on one backbone interface")
def _(topo):
    return [target(n, f"{n}:{i}",
                   [conf(n, "mpls ldp", "address-family ipv4", f"no interface {i}")],
                   [conf(n, "mpls ldp", "address-family ipv4", f"interface {i}")])
            for n, i in router_ifaces(topo, active_only=True)
            if topo.routers[n].get("ldp") and (topo.iface(n, i) or {}).get("isis_metric") is not None]


# ------------------------------------------------------------------ running and recording
def execute(steps):
    """Run docker/vtysh commands in order; report anything FRR complains about."""
    ok = True
    for argv in steps:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        lines = [line for line in (p.stdout + p.stderr).splitlines()
                 if line.strip() and not any(n in line for n in NOISE)]
        if p.returncode != 0 or any(line.lstrip().startswith("%") for line in lines):
            ok = False
            print(f"   ! {' '.join(argv[2:])}\n     " + "\n     ".join(lines or [f"exit code {p.returncode}"]))
    return ok


def log(event):
    with LOG.open("a") as f:
        f.write(json.dumps(event) + "\n")


def describe(state):
    return f"{state['fault']} on {state['target']} ({state['description']})"


def cmd_list(topo, args):
    for name, f in FAULTS.items():
        print(f"{name:<28} {f['layer']:<9} {len(f['build'](topo)):>3} targets  {f['description']}")


def cmd_targets(topo, args):
    for t in FAULTS[args.fault]["build"](topo):
        print(t["label"])


def cmd_inject(topo, args, name=None):
    if STATE.exists():
        sys.exit("A fault is already active. Run 'revert' first.")
    rng = random.Random(args.seed)
    name = name or args.fault
    targets = FAULTS[name]["build"](topo)
    t = rng.choice(targets) if not getattr(args, "target", None) else \
        next((x for x in targets if x["label"] == args.target), None)
    if t is None:
        sys.exit(f"No target '{args.target}'. See: python3 faults/inject.py targets {name}")

    incident = {"id": time.strftime("%Y%m%d-%H%M%S-") + name, "fault": name, "layer": FAULTS[name]["layer"],
                "node": t["node"], "target": t["label"], "description": FAULTS[name]["description"],
                "seed": args.seed, "blind": args.blind, "injected_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    incident["inject_ok"] = execute(t["inject"])
    STATE.write_text(json.dumps({**incident, "revert_steps": t["revert"]}, indent=1))
    log({"event": "inject", **incident})
    if args.blind:
        print(f"Injected incident {incident['id'].split('-' + name)[0]}: details hidden. "
              "Diagnose it, then run 'status --reveal' or 'revert'.")
    else:
        print(f"Injected: {describe(incident)}")
    if not incident["inject_ok"]:
        print("Warning: some inject steps reported errors (above). Revert before the next injection.")


def cmd_random(topo, args):
    name = random.Random(args.seed).choice(sorted(FAULTS))
    args.target = None
    cmd_inject(topo, args, name)


def cmd_status(topo, args):
    if not STATE.exists():
        print("No fault is active.")
        return
    s = json.loads(STATE.read_text())
    age = time.time() - time.mktime(time.strptime(s["injected_at"], "%Y-%m-%dT%H:%M:%S"))
    if s["blind"] and not args.reveal:
        print(f"A hidden fault has been active for {age:.0f} s. Use --reveal to see it.")
    else:
        print(f"Active for {age:.0f} s: {describe(s)}")


def cmd_revert(topo, args):
    if not STATE.exists():
        print("No fault is active.")
        return
    s = json.loads(STATE.read_text())
    ok = execute(s["revert_steps"])
    log({"event": "revert", "id": s["id"], "ok": ok, "reverted_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    STATE.unlink()
    print(f"Reverted: {describe(s)}")
    if not ok:
        print("Some revert steps reported errors (above). Redeploy if validation does not pass.")
    print("Confirm recovery: python3 validate/validate.py topology/netlab.yml --wait 120")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topology", default=str(ROOT / "topology" / "netlab.yml"))
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    p = sub.add_parser("targets")
    p.add_argument("fault", choices=sorted(FAULTS))
    for name in ("inject", "random"):
        p = sub.add_parser(name)
        if name == "inject":
            p.add_argument("fault", choices=sorted(FAULTS))
            p.add_argument("--target", help="a label printed by 'targets'; random if omitted")
        p.add_argument("--seed", type=int, help="make the random choice repeatable")
        p.add_argument("--blind", action="store_true", help="hide what was injected")
    sub.add_parser("status").add_argument("--reveal", action="store_true")
    sub.add_parser("revert")
    args = ap.parse_args()

    topo = Topology(yaml.safe_load(Path(args.topology).read_text()))
    {"list": cmd_list, "targets": cmd_targets, "inject": cmd_inject, "random": cmd_random,
     "status": cmd_status, "revert": cmd_revert}[args.command](topo, args)


if __name__ == "__main__":
    main()
