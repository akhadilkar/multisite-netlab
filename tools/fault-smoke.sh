#!/usr/bin/env bash
# Smoke-test every fault type once on the live lab:
#   inject -> wait for symptoms -> validate (should FAIL) -> revert -> validate (should PASS).
# A fault the network never recovers from triggers a clean redeploy before the next one.
# Usage: tools/fault-smoke.sh [seed]        (about 25 minutes; full output in /tmp/smoke-*.txt)
set -uo pipefail
topo=topology/netlab.yml
seed="${1:-1}"

for f in $(python3 faults/inject.py list | awk '{print $1}'); do
  injected=$(python3 faults/inject.py inject "$f" --seed "$seed")
  sleep 50                                   # longer than OSPF's 40 s dead interval
  python3 validate/validate.py "$topo" > "/tmp/smoke-$f.txt"
  detected=$?
  python3 faults/inject.py revert > /dev/null
  python3 validate/validate.py "$topo" --wait 150 > "/tmp/smoke-$f-after.txt"
  recovered=$?
  fails=$(grep -c "^   FAIL" "/tmp/smoke-$f.txt")
  printf "%-28s detected=%-3s (%2s failing checks)  recovered=%-3s  %s\n" "$f" \
    "$([ $detected -ne 0 ] && echo yes || echo NO)" "$fails" \
    "$([ $recovered -eq 0 ] && echo yes || echo NO)" "${injected#Injected: }"
  if [ $recovered -ne 0 ]; then
    echo "   network did not recover: redeploying"
    ./deploy.sh "$topo" > /tmp/smoke-redeploy.log 2>&1
  fi
done
