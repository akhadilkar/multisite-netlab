#!/usr/bin/env python3
"""Post-deployment validation: is the running network what the YAML says it should be?

Two phases, each run in parallel across all nodes:
  1. collect  - read-only commands on every node (FRR "show" commands, ip, ping, dig)
  2. evaluate - compare that output with topology/netlab.yml (what the network IS:
                routers, links, adjacencies) and validate/expectations.yml (what it
                should DO: routes, paths, DNS)

Usage:
  python3 validate/validate.py topology/netlab.yml [--wait SEC] [--only CATS] [--save FILE] [-v]

Exit codes: 0 all checks pass, 1 some checks fail, 2 a routing daemon crashed.
"""
import argparse
import ipaddress
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generate import needed_daemons  # noqa: E402  same daemon rules as the generator

CATEGORIES = ["daemons", "links", "ospf", "isis", "ldp", "core", "bgp", "bfd", "routes", "paths", "dns"]
ALWAYS_ON = ["zebra", "mgmtd", "staticd"]
IPV4 = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
INITIAL_TTL = 64  # Linux default; every node in the lab runs Linux


# ------------------------------------------------------------------ running commands
def run(node, cmd, timeout=15):
    """Run a shell command inside a container; return (exit code, stdout)."""
    try:
        p = subprocess.run(["docker", "exec", node, "sh", "-c", cmd],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        return 124, ""


def collect(jobs, workers=24):
    """Run {key: (node, cmd)} in parallel; return {key: (exit code, stdout)}."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {key: pool.submit(run, node, cmd) for key, (node, cmd) in jobs.items()}
        return {key: f.result() for key, f in futures.items()}


# ------------------------------------------------------------------ the intended design
class Topology:
    """The YAML source of truth, plus the adjacencies it implies."""

    def __init__(self, data):
        self.routers = data["routers"]
        self.hosts = data.get("hosts", {})
        bridges = list(data.get("bridges", {}))         # YAML order: a set's order changes between runs
        self.p2p = []                                   # ((node, if), (node, if))
        self.segments = {b: [] for b in bridges}        # bridge -> [(node, if)]
        for a, b in data["links"]:
            if a in bridges:
                self.segments[a].append(tuple(b.split(":")))
            elif b in bridges:
                self.segments[b].append(tuple(a.split(":")))
            else:
                self.p2p.append((tuple(a.split(":")), tuple(b.split(":"))))

    def iface(self, node, ifname):
        return self.routers.get(node, {}).get("interfaces", {}).get(ifname)

    def ospf_if(self, node, ifname):
        i = self.iface(node, ifname)
        return i is not None and i.get("area") is not None

    def isis_if(self, node, ifname):
        i = self.iface(node, ifname)
        return i is not None and i.get("isis_metric") is not None

    def ospf_adjacencies(self):
        """(router, neighbor, local interface, on a shared segment?) for every expected adjacency."""
        out = []
        for (a, ai), (b, bi) in self.p2p:
            if self.ospf_if(a, ai) and self.ospf_if(b, bi):
                out += [(a, b, ai, False), (b, a, bi, False)]
        for members in self.segments.values():
            ospf = [(n, i) for n, i in members if self.ospf_if(n, i)]
            out += [(n, m, i, True) for n, i in ospf for m, _ in ospf if m != n]
        return out

    def core_links(self):
        """(router, neighbor, local interface) for every IS-IS link, both directions."""
        out = []
        for (a, ai), (b, bi) in self.p2p:
            if self.isis_if(a, ai) and self.isis_if(b, bi):
                out += [(a, b, ai), (b, a, bi)]
        return out


class Report:
    def __init__(self):
        self.items = []

    def add(self, category, node, check, ok, detail="", warn=False):
        status = "PASS" if ok else ("WARN" if warn else "FAIL")
        self.items.append({"category": category, "node": node, "check": check,
                           "status": status, "detail": detail})

    def count(self, status):
        return sum(1 for i in self.items if i["status"] == status)


# ------------------------------------------------------------------ parsers
def parse_ospf_neighbors(text):
    """'show ip ospf neighbor' -> {(neighbor id, interface): state}"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^(\d+\.\d+\.\d+\.\d+)\s+\d+\s+(\S+).*?\s(\S+?):\d+\.\d+\.\d+\.\d+\s", line)
        if m:
            out[(m.group(1), m.group(3))] = m.group(2)
    return out


def parse_isis_neighbors(text):
    """'show isis neighbor' -> {(neighbor hostname, interface): state}"""
    out = {}
    for line in text.splitlines():
        p = line.split()
        if len(p) >= 4 and p[2] in ("1", "2"):
            out[(p[0], p[1])] = p[3]
    return out


def parse_ldp_neighbors(text):
    """'show mpls ldp neighbor' -> {neighbor id: state}"""
    rows = (line.split() for line in text.splitlines())
    return {p[1]: p[2] for p in rows if len(p) >= 3 and p[0] == "ipv4"}


def parse_bfd_peers(text):
    """'show bfd peers brief' -> {peer address: status}"""
    rows = (line.split() for line in text.splitlines())
    return {p[2]: p[3] for p in rows if len(p) >= 4 and IPV4.match(p[2])}


def parse_json(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def link_state(addrs, node, ifname):
    """(operstate, mtu) of one interface from 'ip -j addr', or None if it doesn't exist."""
    for link in addrs.get(node) or []:
        if link.get("ifname") == ifname:
            return link.get("operstate"), link.get("mtu")
    return None


def lab_address(name, topo, addrs):
    """A node's lab address: router loopback, static host IP, or a DHCP host's eth1 address."""
    if IPV4.match(str(name)):
        return name
    if name in topo.routers:
        return topo.routers[name]["router_id"]
    host = topo.hosts.get(name, {})
    if host.get("ip"):
        return host["ip"].split("/")[0]
    for link in addrs.get(name) or []:
        if link.get("ifname") == "eth1":
            for a in link.get("addr_info", []):
                if a.get("family") == "inet":
                    return a["local"]
    return None


# ------------------------------------------------------------------ phase 1: collect
def state_jobs(topo, expect, cats):
    jobs = {}
    for name, r in topo.routers.items():
        if "daemons" in cats:
            daemons = " ".join(ALWAYS_ON + needed_daemons(r))
            jobs[(name, "daemons")] = (name, f"for d in {daemons}; do pidof $d >/dev/null || echo MISSING $d; done; "
                                             "ls /var/tmp/frr/*/crashlog 2>/dev/null; echo DONE")
        if "ospf" in cats and r.get("loopback_area") is not None:
            jobs[(name, "ospf")] = (name, 'vtysh -c "show ip ospf neighbor"')
        if "isis" in cats and r.get("isis"):
            jobs[(name, "isis")] = (name, 'vtysh -c "show isis neighbor"')
        if "ldp" in cats and r.get("ldp"):
            jobs[(name, "ldp")] = (name, 'vtysh -c "show mpls ldp neighbor"')
        if "bgp" in cats and r.get("bgp"):
            jobs[(name, "bgp")] = (name, 'vtysh -c "show bgp summary json"')
        if "bfd" in cats and any(n.get("bfd") for n in r.get("bgp", {}).get("neighbors", [])):
            jobs[(name, "bfd")] = (name, 'vtysh -c "show bfd peers brief"')
    if "ospf" in cats:  # who each member of a shared segment believes is the DR
        for members in topo.segments.values():
            for n, i in members:
                if topo.ospf_if(n, i):
                    jobs[(n, "ospf_if", i)] = (n, f'vtysh -c "show ip ospf interface {i}"')
    if "core" in cats:  # traffic between backbone loopbacks: exercises the MPLS label tables
        core = [n for n, r in topo.routers.items() if r.get("ldp")]
        for a in core:
            for b in core:
                if a != b:
                    jobs[("core", a, b)] = (a, f"ping -c 2 -W 1 -I {topo.routers[a]['router_id']} "
                                               f"{topo.routers[b]['router_id']}")
    for name in list(topo.routers) + list(topo.hosts):  # links and paths both need this
        jobs[(name, "addr")] = (name, "ip -j addr show")
    if "routes" in cats:
        for idx, e in enumerate(expect.get("routes", [])):
            if e.get("unreachable"):
                probe = next(ipaddress.ip_network(e["prefix"]).hosts())
                jobs[("route", idx)] = (e["node"], f"ip route get {probe}")
            else:
                jobs[("route", idx)] = (e["node"], f"ip route show {e['prefix']}")
    return jobs


def probe_jobs(topo, expect, addrs, cats):
    """Phase 1b: traffic tests, which need DHCP hosts' addresses from phase 1."""
    jobs = {}
    if "paths" in cats:
        for idx, p in enumerate(expect.get("paths", [])):
            dst = lab_address(p["to"], topo, addrs)
            if dst:
                jobs[("ping", idx)] = (p["from"], f"ping -c 3 -i 0.2 -W 1 {dst}")
                if p.get("mtu"):
                    jobs[("pmtu", idx)] = (p["from"], f"ping -c 3 -i 0.2 -W 1 -M do -s {p['mtu'] - 28} {dst} 2>&1")
    if "dns" in cats:
        for idx, d in enumerate(expect.get("dns", [])):
            jobs[("dns", idx)] = (d["from"], f"dig +short +time=1 +tries=1 @{d['server']} {d['name']}")
    return jobs


# ------------------------------------------------------------------ phase 2: evaluate
def check_daemons(topo, data, rep):
    crashed = False
    for name in topo.routers:
        out = data[(name, "daemons")][1]
        if "DONE" not in out:
            rep.add("daemons", name, "container reachable", False, "docker exec failed")
            continue
        missing = [line.split()[1] for line in out.splitlines() if line.startswith("MISSING")]
        crashes = [line.split("/")[-2].split(".")[0] for line in out.splitlines() if line.endswith("/crashlog")]
        rep.add("daemons", name, "routing daemons running", not missing,
                "missing: " + ", ".join(missing) if missing else "all running")
        if crashes:
            crashed = True
            rep.add("daemons", name, "no daemon crashes", False,
                    f"{len(crashes)} crash report(s) from " + ", ".join(sorted(set(crashes))))
    return crashed


def check_links(topo, addrs, rep):
    def up(node, ifname):
        st = link_state(addrs, node, ifname)
        if st is None:
            reason = "node unreachable" if addrs.get(node) is None else "interface missing"
            rep.add("links", node, f"{ifname} up", False, reason)
            return None
        rep.add("links", node, f"{ifname} up", st[0] == "UP", f"state {st[0]}")
        return st[1]

    for (a, ai), (b, bi) in topo.p2p:
        ma, mb = up(a, ai), up(b, bi)
        if ma and mb:
            rep.add("links", a, f"{ai} MTU matches {b}:{bi}", ma == mb, f"{ma} vs {mb}")
    for seg, members in topo.segments.items():
        mtus = {f"{n}:{i}": up(n, i) for n, i in members}
        known = {k: v for k, v in mtus.items() if v}
        rep.add("links", seg, "MTU consistent on segment", len(set(known.values())) <= 1,
                ", ".join(f"{k}={v}" for k, v in known.items()))


def check_ospf(topo, data, rep):
    for node, peer, ifname, shared in topo.ospf_adjacencies():
        nbrs = parse_ospf_neighbors(data[(node, "ospf")][1])
        state = nbrs.get((topo.routers[peer]["router_id"], ifname))
        # on a shared segment two DROthers stay in 2-Way by design
        ok = bool(state) and (state.startswith("Full") or (shared and state.startswith("2-Way")))
        rep.add("ospf", node, f"adjacency with {peer} on {ifname}", ok, state or "neighbor missing")

    for seg, members in topo.segments.items():
        ospf = [(n, i) for n, i in members if topo.ospf_if(n, i)]
        if len(ospf) < 2:
            continue

        def rank(member):  # highest priority wins, then highest router ID
            n, i = member
            return (topo.iface(n, i).get("priority", 1),
                    int(ipaddress.ip_address(topo.routers[n]["router_id"])))

        want = max(ospf, key=rank)[0]
        want_id = topo.routers[want]["router_id"]
        for n, i in ospf:
            m = re.search(r"(?<!Backup )Designated Router \(ID\) (\S+)", data[(n, "ospf_if", i)][1])
            seen = m.group(1) if m else "none"
            # a warning, not a failure: DR election is non-preemptive, so after a restart
            # another router can legitimately keep the DR role
            rep.add("ospf", n, f"{want} is DR on {seg}", seen == want_id, f"sees DR {seen}", warn=True)


def check_isis(topo, data, rep):
    for node, peer, ifname in topo.core_links():
        state = parse_isis_neighbors(data[(node, "isis")][1]).get((peer, ifname))
        rep.add("isis", node, f"adjacency with {peer} on {ifname}", state == "Up", state or "neighbor missing")


def check_ldp(topo, data, rep):
    for node, peer, _ in topo.core_links():
        if topo.routers[node].get("ldp") and topo.routers[peer].get("ldp"):
            state = parse_ldp_neighbors(data[(node, "ldp")][1]).get(topo.routers[peer]["router_id"])
            rep.add("ldp", node, f"session with {peer}", state == "OPERATIONAL", state or "session missing")


def check_core(topo, data, rep):
    for key, (_, out) in sorted((k, v) for k, v in data.items() if k[0] == "core"):
        _, a, b = key
        replies = len(re.findall(r"ttl=\d+", out))
        rep.add("core", a, f"loopback reaches {b} ({topo.routers[b]['router_id']})", replies > 0,
                f"{replies}/2 replies")


def check_bgp(topo, data, rep):
    for name, r in topo.routers.items():
        if not r.get("bgp"):
            continue
        summary = parse_json(data[(name, "bgp")][1]) or {}
        peers = summary.get("ipv4Unicast", {}).get("peers", {})
        for n in r["bgp"]["neighbors"]:
            p = peers.get(n["ip"], {})
            state = p.get("state", "missing")
            detail = f"Established, {p.get('pfxRcd', 0)} prefixes received" if state == "Established" else state
            rep.add("bgp", name, f"session {n['desc']} ({n['ip']})", state == "Established", detail)


def check_bfd(topo, data, rep):
    for name, r in topo.routers.items():
        if (name, "bfd") not in data:
            continue
        peers = parse_bfd_peers(data[(name, "bfd")][1])
        for n in r["bgp"]["neighbors"]:
            if n.get("bfd"):
                status = peers.get(n["ip"])
                rep.add("bfd", name, f"peer {n['desc']} ({n['ip']})", status == "up", status or "no session")


def check_routes(expect, data, rep):
    for idx, e in enumerate(expect.get("routes", [])):
        rc, out = data[("route", idx)]
        node, prefix = e["node"], e["prefix"]
        text = " ".join(out.split())
        if e.get("unreachable"):
            rep.add("routes", node, f"no route towards {prefix}", rc != 0, "unreachable" if rc != 0 else text)
        elif e.get("absent"):
            rep.add("routes", node, f"no {prefix} route", not text, text or "absent")
        else:
            wanted = [f"{k} {e[k]}" for k in ("proto", "via", "encap") if e.get(k)]
            problems = ["route missing"] if not text else [f"expected {w}" for w in wanted if w not in text]
            rep.add("routes", node, " ".join([f"route {prefix}"] + wanted), not problems,
                    "; ".join(problems + ([text] if text else [])))


def check_paths(topo, expect, data, rep):
    max_rtt = expect.get("max_rtt_ms", 20)
    for idx, p in enumerate(expect.get("paths", [])):
        src, dst = p["from"], p["to"]
        if ("ping", idx) not in data:
            rep.add("paths", src, f"reach {dst}", False, "target address unknown")
            continue
        out = data[("ping", idx)][1]
        ttls = [int(t) for t in re.findall(r"ttl=(\d+)", out)]
        rtts = [float(t) for t in re.findall(r"time=([\d.]+) ms", out)]
        if not ttls:
            rep.add("paths", src, f"reach {dst}", False, "no reply")
            continue
        hops = INITIAL_TTL - ttls[0]
        problems = []
        if p.get("ttl") and ttls[0] != p["ttl"]:
            problems.append(f"different path: {hops} router hops instead of {INITIAL_TTL - p['ttl']}")
        if len(ttls) < 3:
            problems.append(f"packet loss: {3 - len(ttls)} of 3 lost")
        if max(rtts, default=0) > max_rtt:
            problems.append(f"latency above {max_rtt} ms")
        detail = f"{hops} router hops, {len(ttls)}/3 replies, max {max(rtts, default=0):.1f} ms"
        rep.add("paths", src, f"reach {dst}", not problems, "; ".join(problems + [detail]))
        if ("pmtu", idx) in data:
            out = data[("pmtu", idx)][1]
            replies = len(re.findall(r"ttl=\d+", out))
            mtu = re.search(r"mtu\s*=\s*(\d+)", out)
            if replies:
                detail = f"pass ({replies}/3 replies)"
            elif mtu:
                detail = f"too big for the path (path MTU {mtu.group(1)})"
            else:
                detail = "no reply at all (loss or outage, not proven to be MTU)"
            rep.add("paths", src, f"{p['mtu']}-byte packets to {dst} with DF set", bool(replies), detail)


def check_dns(expect, data, rep):
    for idx, d in enumerate(expect.get("dns", [])):
        lines = data[("dns", idx)][1].strip().splitlines()
        answer = lines[0] if lines else "no answer"
        ok = bool(IPV4.match(answer)) and ipaddress.ip_address(answer) in ipaddress.ip_network(d["in"])
        rep.add("dns", d["from"], f"{d['name']} resolves inside {d['in']}", ok, answer)


# ------------------------------------------------------------------ driver
def validate_once(topo, expect, cats):
    data = collect(state_jobs(topo, expect, cats))
    addrs = {k[0]: parse_json(v[1]) for k, v in data.items() if len(k) == 2 and k[1] == "addr"}
    data.update(collect(probe_jobs(topo, expect, addrs, cats)))

    rep, crashed = Report(), False
    if "daemons" in cats:
        crashed = check_daemons(topo, data, rep)
    if "links" in cats:
        check_links(topo, addrs, rep)
    if "ospf" in cats:
        check_ospf(topo, data, rep)
    if "isis" in cats:
        check_isis(topo, data, rep)
    if "ldp" in cats:
        check_ldp(topo, data, rep)
    if "core" in cats:
        check_core(topo, data, rep)
    if "bgp" in cats:
        check_bgp(topo, data, rep)
    if "bfd" in cats:
        check_bfd(topo, data, rep)
    if "routes" in cats:
        check_routes(expect, data, rep)
    if "paths" in cats:
        check_paths(topo, expect, data, rep)
    if "dns" in cats:
        check_dns(expect, data, rep)
    return rep, data, crashed


def print_report(rep, elapsed, verbose):
    for cat in CATEGORIES:
        items = [i for i in rep.items if i["category"] == cat]
        if not items:
            continue
        passed = sum(1 for i in items if i["status"] == "PASS")
        print(f"{cat:<8} {passed:>3}/{len(items)} passed")
        for i in items:
            if verbose or i["status"] != "PASS":
                print(f"   {i['status']}  {i['node']:<7} {i['check']}: {i['detail']}")
    total, fails, warns = len(rep.items), rep.count("FAIL"), rep.count("WARN")
    verdict = "NETWORK OK" if not fails else "NETWORK DEGRADED"
    print(f"\n{verdict}: {total - fails - warns}/{total} checks passed, {fails} failed, "
          f"{warns} warnings, in {elapsed:.1f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("topology")
    ap.add_argument("--expect", default=str(ROOT / "validate" / "expectations.yml"))
    ap.add_argument("--wait", type=int, default=0, help="retry for up to SEC seconds until everything passes")
    ap.add_argument("--only", help="comma-separated categories: " + ",".join(CATEGORIES))
    ap.add_argument("--save", help="write every check and all raw command output to this JSON file")
    ap.add_argument("-v", "--verbose", action="store_true", help="also list passing checks")
    args = ap.parse_args()

    topo = Topology(yaml.safe_load(Path(args.topology).read_text()))
    expect = yaml.safe_load(Path(args.expect).read_text()) or {}
    cats = args.only.split(",") if args.only else CATEGORIES
    deadline = time.time() + args.wait

    while True:
        start = time.time()
        rep, data, crashed = validate_once(topo, expect, cats)
        elapsed = time.time() - start
        fails = rep.count("FAIL")
        if crashed or not fails or time.time() >= deadline:
            break
        print(f"  not converged yet ({fails} checks failing), retrying in 5 s ...", flush=True)
        time.sleep(5)

    print_report(rep, elapsed, args.verbose)
    if args.save:
        snapshot = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "checks": rep.items,
                    "raw": {"|".join(map(str, k)): v[1] for k, v in data.items()}}
        Path(args.save).write_text(json.dumps(snapshot, indent=1))
    if crashed:
        print("A routing daemon crashed (exit 2): redeploy rather than wait.")
        sys.exit(2)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
