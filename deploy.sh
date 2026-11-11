#!/usr/bin/env bash
# Generate configs, prepare host bridges, and deploy a lab.
# Usage: ./deploy.sh topology/site-a.yml
set -euo pipefail

topo="${1:?usage: ./deploy.sh topology/<site>.yml}"
python3 generate.py "$topo"

lab=$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["lab_name"])' "$topo")
bridges=$(python3 -c 'import sys, yaml; print(" ".join(yaml.safe_load(open(sys.argv[1])).get("bridges", [])))' "$topo")

for br in $bridges; do
  ip link show "$br" &>/dev/null || sudo ip link add "$br" type bridge
  sudo ip link set "$br" up
  # Docker's firewall drops bridged traffic by default; allow this bridge.
  sudo iptables -C FORWARD -i "$br" -j ACCEPT 2>/dev/null || sudo iptables -I FORWARD -i "$br" -j ACCEPT
done

containerlab deploy -t "build/$lab/lab.clab.yml" --reconfigure
