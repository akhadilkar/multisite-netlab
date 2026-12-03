#!/usr/bin/env python3
"""Prometheus exporter for the lab: the validator's view of the network, as metrics.

Every --interval seconds it runs the full validation (the same checks as validate.py)
and reads every router's interface counters, then serves the latest results on
/metrics. Prometheus scrapes it; Grafana graphs it.

Usage: python3 monitoring/exporter.py [--port 9200] [--interval 15]
"""
import argparse
import json
import sys
import threading
import time
import traceback
from pathlib import Path

import yaml
from prometheus_client import start_http_server
from prometheus_client.core import REGISTRY, CounterMetricFamily, GaugeMetricFamily

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "validate"))
import validate as V  # noqa: E402  reuse the validator's collection, parsers and checks

FAULT_STATE = ROOT / "faults" / "active.json"


def active_fault():
    """The injected fault, for dashboards only; hidden while a blind exercise is running."""
    try:
        s = json.loads(FAULT_STATE.read_text())
        return None if s.get("blind") else (s["fault"], s["target"])
    except (OSError, ValueError, KeyError):
        return None


class LabCollector:
    def __init__(self, topo, expect):
        self.topo, self.expect = topo, expect
        self.lock = threading.Lock()
        self.snapshot = None

    def refresh(self):
        start = time.time()
        rep, data, crashed = V.validate_once(self.topo, self.expect, V.CATEGORIES)
        stats = V.collect({(n, "stats"): (n, "ip -j -s link show") for n in self.topo.routers})
        snap = {"rep": rep, "data": data, "crashed": crashed, "stats": stats,
                "seconds": time.time() - start, "fault": active_fault(), "at": time.time()}
        with self.lock:
            self.snapshot = snap

    def collect(self):
        with self.lock:
            s = self.snapshot
        if s is None:
            return
        topo = self.topo

        g = GaugeMetricFamily("netlab_check_ok", "1 if a validation check passes (warnings count as passing)",
                              labels=["category", "node", "check"])
        for i in s["rep"].items:
            g.add_metric([i["category"], i["node"], i["check"]], 0 if i["status"] == "FAIL" else 1)
        yield g

        g = GaugeMetricFamily("netlab_checks", "Validation checks by result", labels=["status"])
        for status in ("PASS", "FAIL", "WARN"):
            g.add_metric([status], s["rep"].count(status))
        yield g
        yield GaugeMetricFamily("netlab_validation_seconds", "Duration of the last validation run",
                                value=s["seconds"])
        yield GaugeMetricFamily("netlab_daemon_crash", "1 if any routing daemon has left a crash report",
                                value=1 if s["crashed"] else 0)
        yield GaugeMetricFamily("netlab_last_refresh_timestamp_seconds", "When the exporter last refreshed",
                                value=s["at"])

        up = GaugeMetricFamily("netlab_bgp_session_up", "1 if the BGP session is Established",
                               labels=["router", "peer", "desc"])
        pfx = GaugeMetricFamily("netlab_bgp_prefixes_received", "Prefixes received on a BGP session",
                                labels=["router", "peer", "desc"])
        for name, r in topo.routers.items():
            if (name, "bgp") not in s["data"]:
                continue
            peers = (V.parse_json(s["data"][(name, "bgp")][1]) or {}).get("ipv4Unicast", {}).get("peers", {})
            for n in r["bgp"]["neighbors"]:
                p = peers.get(n["ip"], {})
                up.add_metric([name, n["ip"], n["desc"]], 1 if p.get("state") == "Established" else 0)
                pfx.add_metric([name, n["ip"], n["desc"]], p.get("pfxRcd", 0) or 0)
        yield up
        yield pfx

        g = GaugeMetricFamily("netlab_ospf_full_neighbors", "OSPF neighbors in state Full", labels=["router"])
        for name in topo.routers:
            if (name, "ospf") in s["data"]:
                states = V.parse_ospf_neighbors(s["data"][(name, "ospf")][1]).values()
                g.add_metric([name], sum(1 for st in states if st.startswith("Full")))
        yield g

        oper = GaugeMetricFamily("netlab_interface_up", "1 if the interface is operationally up",
                                 labels=["node", "ifname"])
        byte = CounterMetricFamily("netlab_interface_bytes", "Bytes through an interface",
                                   labels=["node", "ifname", "direction"])
        drop = CounterMetricFamily("netlab_interface_dropped", "Packets dropped by an interface",
                                   labels=["node", "ifname", "direction"])
        for (node, _), (_, out) in s["stats"].items():
            for link in V.parse_json(out) or []:
                ifname = link.get("ifname", "")
                if ifname in ("lo", "eth0"):  # skip loopback and the management network
                    continue
                oper.add_metric([node, ifname], 1 if link.get("operstate") in ("UP", "UNKNOWN") else 0)
                for d in ("rx", "tx"):
                    st = link.get("stats64", {}).get(d, {})
                    byte.add_metric([node, ifname, d], st.get("bytes", 0))
                    drop.add_metric([node, ifname, d], st.get("dropped", 0))
        yield oper
        yield byte
        yield drop

        g = GaugeMetricFamily("netlab_fault_active", "Injected fault (ground truth, for demos; hidden if blind)",
                              labels=["fault", "target"])
        if s["fault"]:
            g.add_metric(list(s["fault"]), 1)
        yield g


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topology", default=str(ROOT / "topology" / "netlab.yml"))
    ap.add_argument("--expect", default=str(ROOT / "validate" / "expectations.yml"))
    ap.add_argument("--port", type=int, default=9200)
    ap.add_argument("--interval", type=int, default=15)
    args = ap.parse_args()

    topo = V.Topology(yaml.safe_load(Path(args.topology).read_text()))
    expect = yaml.safe_load(Path(args.expect).read_text()) or {}
    collector = LabCollector(topo, expect)
    REGISTRY.register(collector)
    start_http_server(args.port, addr="0.0.0.0")
    print(f"exporter: serving http://0.0.0.0:{args.port}/metrics, refreshing every {args.interval} s", flush=True)
    while True:
        try:
            collector.refresh()
        except Exception:  # keep serving the last good snapshot if one refresh fails
            traceback.print_exc()
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
