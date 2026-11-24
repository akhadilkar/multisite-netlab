#!/usr/bin/env bash
# Redeploy a topology N times; after each deploy, count ospfd crash reports per router.
# Usage: tools/ospf-stability.sh <topology.yml> [runs]
set -uo pipefail
topo="${1:?usage: tools/ospf-stability.sh <topology.yml> [runs]}"
runs="${2:-4}"
routers=$(python3 -c 'import sys, yaml
t = yaml.safe_load(open(sys.argv[1]))
print(" ".join(n for n, r in t["routers"].items() if r.get("loopback_area") is not None))' "$topo")

bad=0
for i in $(seq 1 "$runs"); do
  VALIDATE=0 ./deploy.sh "$topo" > /tmp/ospf-stability-deploy.log 2>&1 \
    || { echo "run $i: deploy failed (see /tmp/ospf-stability-deploy.log)"; exit 1; }
  sleep 60
  crashed=""
  for r in $routers; do
    n=$(docker exec "$r" sh -c 'ls /var/tmp/frr/ospfd.*/crashlog 2>/dev/null | wc -l')
    [ "$n" -gt 0 ] && crashed="$crashed $r($n)"
  done
  if [ -n "$crashed" ]; then
    bad=$((bad + 1)); echo "run $i: CRASH on$crashed"
  else
    echo "run $i: stable"
  fi
done
echo "summary: $bad of $runs runs had an ospfd crash"
