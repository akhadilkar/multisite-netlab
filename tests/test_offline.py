"""Offline tests: they need no lab, only the repository and its saved evidence bundles.

Run:  python3 -m unittest discover -s tests -v
"""
import copy
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
for sub in ("validate", "diagnose", "faults", "triage"):
    sys.path.insert(0, str(ROOT / sub))
import validate as V  # noqa: E402
import diagnose as D  # noqa: E402
import evaluate as E  # noqa: E402
import triage as T  # noqa: E402

TOPO_TEXT = (ROOT / "topology" / "netlab.yml").read_text()


def topology():
    return V.Topology(yaml.safe_load(TOPO_TEXT))


def incidents():
    """Every scored incident with its evidence bundle: (run folder, incident record)."""
    for f in sorted((ROOT / "diagnose" / "results").glob("run-*/incidents.jsonl")):
        for line in f.read_text().splitlines():
            if line.strip():
                yield f.parent, json.loads(line)


class ReplayDiagnoser(unittest.TestCase):
    """Re-run the diagnoser's rules on all 72 saved incidents (12 dev + 60 test)."""

    def test_every_incident_is_diagnosed_correctly(self):
        topo, n = topology(), 0
        for run, inc in incidents():
            with self.subTest(incident=inc["id"]):
                bundle = json.loads((run / "evidence" / f"{inc['id']}.json").read_text())
                d = D.replay(topo, bundle)["diagnosis"]
                self.assertIsNotNone(d, "no diagnosis")
                self.assertEqual(d["fault"], inc["truth_fault"])
                self.assertTrue(E.location_ok(inc["truth_fault"], inc["truth_location"], d["location"]),
                                f"diagnosed {d['location']}, truth {inc['truth_location']}")
                # and the replay agrees with what the live run recorded
                self.assertEqual((d["fault"], d["location"]), (inc["diag_fault"], inc["diag_location"]))
            n += 1
        self.assertEqual(n, 72)


class ProbeOrder(unittest.TestCase):
    """Regression tests for troubleshooting log entry 17 (probe labels depended on set order)."""

    def test_probe_order_is_the_same_in_every_process(self):
        code = ("import sys, yaml; sys.path[:0] = ['validate', 'diagnose']; import validate as V, diagnose as D; "
                "t = V.Topology(yaml.safe_load(open('topology/netlab.yml'))); "
                "print([p['link'] for p in D.probe_pairs(t)])")
        outputs = {subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                                  env={**os.environ, "PYTHONHASHSEED": seed}).stdout for seed in ("1", "2", "3", "4")}
        self.assertEqual(len(outputs), 1, "probe order differs between processes")

    def test_bundle_numbered_in_another_order_is_realigned(self):
        topo = topology()
        run, inc = next((r, i) for r, i in incidents() if i["id"] == "20261201-080904-link-loss")
        raw = json.loads((run / "evidence" / f"{inc['id']}.json").read_text())["raw"]
        aligned = D.align_probes(topo, raw)
        # renumber the probes as a process with the segments in reverse order would have
        rev = copy.copy(topo)
        rev.segments = dict(reversed(list(topo.segments.items())))
        index_now = {p["link"]: i for i, p in enumerate(D.probe_pairs(topo))}
        scrambled = {k: v for k, v in aligned.items() if not k.startswith("probe|")}
        for i, p in enumerate(D.probe_pairs(rev)):
            scrambled[f"probe|{i}"] = aligned[f"probe|{index_now[p['link']]}"]
        self.assertNotEqual(scrambled, aligned, "test needs an order that actually differs")
        self.assertEqual(D.align_probes(topo, scrambled), aligned)

    def test_llm_evidence_labels_the_lossy_probe_correctly(self):
        topo = topology()
        run, inc = next((r, i) for r, i in incidents() if i["id"] == "20261201-080904-link-loss")
        bundle = json.loads((run / "evidence" / f"{inc['id']}.json").read_text())
        text = T.build_evidence(bundle["raw"], bundle["result"]["symptoms"], topo, TOPO_TEXT)
        lossy = [l for l in text.splitlines() if "14/20 replies" in l]
        self.assertEqual(len(lossy), 1)
        self.assertTrue(lossy[0].startswith("a-acc1:eth2 -> dns-a:eth1"), lossy[0])


class Generator(unittest.TestCase):
    """The YAML renders without errors into a config for every router."""

    def test_generate_renders_every_router(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for item in ("generate.py", "templates", "topology"):
                src = ROOT / item
                (shutil.copytree if src.is_dir() else shutil.copy)(src, Path(tmp) / item)
            r = subprocess.run([sys.executable, "generate.py", "topology/netlab.yml"], cwd=tmp,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            lab = yaml.safe_load(TOPO_TEXT)["lab_name"]
            for name in topology().routers:
                conf = next(Path(tmp, "build", lab).rglob(f"{name}/frr.conf"), None)
                self.assertIsNotNone(conf, f"no frr.conf for {name}")
                self.assertIn(f"hostname {name}", conf.read_text())


if __name__ == "__main__":
    unittest.main()
