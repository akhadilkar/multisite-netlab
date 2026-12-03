#!/usr/bin/env bash
# Stop monitoring. Prometheus and Grafana data stay in Docker volumes for next time.
cd "$(dirname "$0")/.."
[ -f monitoring/.exporter.pid ] && kill "$(cat monitoring/.exporter.pid)" 2>/dev/null
rm -f monitoring/.exporter.pid
docker rm -f netlab-prometheus netlab-grafana > /dev/null 2>&1
for n in h1 hb1 inet; do docker exec "$n" pkill -f netlab-probe 2>/dev/null; done
echo "monitoring stopped"
