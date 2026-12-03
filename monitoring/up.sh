#!/usr/bin/env bash
# Start monitoring after ./deploy.sh: probes, the lab exporter, Prometheus and Grafana.
# Run with the project's venv active. Grafana: http://<VM address>:3000 (admin / netlab)
set -euo pipefail
cd "$(dirname "$0")/.."
PROM_IMAGE=prom/prometheus:v3.5.0
GRAFANA_IMAGE=grafana/grafana:12.1.0

bash monitoring/probes.sh

if [ -f monitoring/.exporter.pid ] && kill -0 "$(cat monitoring/.exporter.pid)" 2>/dev/null; then
  echo "exporter already running"
else
  nohup python3 monitoring/exporter.py > monitoring/exporter.log 2>&1 &
  echo $! > monitoring/.exporter.pid
  echo "exporter started (log: monitoring/exporter.log)"
fi

docker rm -f netlab-prometheus netlab-grafana >/dev/null 2>&1 || true
docker run -d --name netlab-prometheus --network clab --add-host host.docker.internal:host-gateway \
  -p 9090:9090 -v "$PWD/monitoring/prometheus.yml:/etc/prometheus/prometheus.yml:ro" \
  -v netlab-prometheus-data:/prometheus "$PROM_IMAGE" > /dev/null
docker run -d --name netlab-grafana --network clab -p 3000:3000 \
  -e GF_SECURITY_ADMIN_PASSWORD=netlab -e GF_AUTH_ANONYMOUS_ENABLED=true -e GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer \
  -v "$PWD/monitoring/grafana/provisioning:/etc/grafana/provisioning:ro" \
  -v "$PWD/monitoring/grafana/dashboards:/etc/grafana/dashboards:ro" \
  -v netlab-grafana-data:/var/lib/grafana "$GRAFANA_IMAGE" > /dev/null
ip=$(hostname -I | awk '{print $1}')
echo "Prometheus: http://$ip:9090   Grafana: http://$ip:3000 (admin / netlab)"
