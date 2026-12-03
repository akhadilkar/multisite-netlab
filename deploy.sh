#!/usr/bin/env bash
# Generate configs, deploy a lab and validate it.
# Usage: ./deploy.sh topology/<site>.yml      (VALIDATE=0 ./deploy.sh ... skips validation)
# If validation reports a crashed routing daemon (exit code 2) the lab is redeployed,
# up to 3 attempts: see docs/troubleshooting-log.md, entry 9.
set -euo pipefail

topo="${1:?usage: ./deploy.sh topology/<site>.yml}"
python3 generate.py "$topo"
lab=$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["lab_name"])' "$topo")

for attempt in 1 2 3; do
  bash "build/$lab/pre-deploy.sh"
  containerlab deploy -t "build/$lab/lab.clab.yml" --reconfigure
  bash "build/$lab/post-deploy.sh"
  [ "${VALIDATE:-1}" = "0" ] && exit 0

  echo ">>> validating (waits up to 180 s for the protocols to converge)"
  rc=0
  python3 validate/validate.py "$topo" --wait 180 || rc=$?
  if [ "$rc" -eq 0 ] && docker ps --format '{{.Names}}' | grep -qx netlab-prometheus; then
    bash monitoring/probes.sh || echo ">>> warning: could not restart the monitoring probes"
  fi
  [ "$rc" -ne 2 ] && exit "$rc"
  echo ">>> deploy $attempt of 3: a routing daemon crashed; redeploying"
done
echo ">>> routing daemons crashed on 3 consecutive deploys; giving up"
exit 2
