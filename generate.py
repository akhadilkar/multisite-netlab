#!/usr/bin/env python3
"""Render FRR configs and a containerlab topology from a YAML source of truth.

Usage: python3 generate.py topology/site-a.yml
Output: build/<lab_name>/ (one folder per router + lab.clab.yml)
"""
import re
import sys
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
BASE_DAEMONS = TEMPLATES / "daemons.base"
FRR_FILES = ("daemons", "frr.conf", "vtysh.conf")


def render_daemons(enabled):
    """Return the base daemons file with the listed daemons switched on."""
    text = BASE_DAEMONS.read_text()
    for daemon in enabled:
        text, count = re.subn(rf"^{daemon}=no", f"{daemon}=yes", text, flags=re.M)
        if count == 0:
            sys.exit(f"error: daemon '{daemon}' not found in {BASE_DAEMONS}")
    return text


def bridge_endpoint(bridge, peer):
    """Bridge-side port name, e.g. br-a0 + a-core1:eth1 -> br-a0:a-core1-eth1."""
    port = peer.replace(":", "-")
    if len(port) > 15:  # Linux interface-name limit
        sys.exit(f"error: host port name '{port}' exceeds 15 characters")
    return f"{bridge}:{port}"


def main(topo_path):
    topo = yaml.safe_load(Path(topo_path).read_text())
    lab = topo["lab_name"]
    out = ROOT / "build" / lab
    out.mkdir(parents=True, exist_ok=True)

    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    frr_template = env.get_template("frr.conf.j2")

    nodes = {}
    for name, router in topo["routers"].items():
        node_dir = out / name
        node_dir.mkdir(exist_ok=True)
        (node_dir / "frr.conf").write_text(frr_template.render(name=name, r=router))
        (node_dir / "daemons").write_text(render_daemons(router.get("daemons", ["ospfd"])))
        (node_dir / "vtysh.conf").write_text("service integrated-vtysh-config\n")
        nodes[name] = {
            "kind": "linux",
            "image": topo["image"],
            "binds": [f"{name}/{f}:/etc/frr/{f}" for f in FRR_FILES],
        }

    bridges = set(topo.get("bridges", []))
    for bridge in bridges:
        nodes[bridge] = {"kind": "bridge"}

    links = []
    for a, b in topo["links"]:
        endpoints = []
        for end, other in ((a, b), (b, a)):
            endpoints.append(bridge_endpoint(end, other) if end in bridges else end)
        links.append({"endpoints": endpoints})

    clab = {"name": lab, "topology": {"nodes": nodes, "links": links}}
    (out / "lab.clab.yml").write_text(yaml.safe_dump(clab, sort_keys=False))
    print(f"Generated {len(topo['routers'])} routers and {len(links)} links -> {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
