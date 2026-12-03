#!/usr/bin/env bash
# (Re)start the Go probe on the lab hosts: h1 (Site A) and hb1 (Site B) probe each other and
# the internet host; inet only answers. deploy.sh runs this after a deploy when monitoring is up.
set -euo pipefail
cd "$(dirname "$0")/.."
bin=monitoring/probe/netlab-probe
if [ ! -x "$bin" ]; then
  echo "building the probe"
  (cd monitoring/probe && CGO_ENABLED=0 go build -o netlab-probe .)
fi
h1_ip=$(docker exec h1 ip -4 -o addr show eth1 | awk '{print $4}' | cut -d/ -f1)
[ -n "$h1_ip" ] || { echo "h1 has no DHCP address yet; try again in a few seconds"; exit 1; }

start() {  # start NODE [probe flags...]
  local node=$1; shift
  docker exec "$node" pkill -f netlab-probe 2>/dev/null || true
  docker cp "$bin" "$node:/usr/local/bin/netlab-probe" >/dev/null
  docker exec -d "$node" netlab-probe -name "$node" "$@"
}
start inet
start h1  -targets "hb1=10.16.10.10:7007,inet=203.0.113.10:7007"
start hb1 -targets "h1=${h1_ip}:7007,inet=203.0.113.10:7007"
echo "probes running: h1 <-> hb1 and both -> inet (metrics on port 9101)"
