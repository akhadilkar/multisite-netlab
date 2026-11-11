#!/usr/bin/env bash
# Generate configs and deploy a lab. Usage: ./deploy.sh topology/<site>.yml
set -euo pipefail

topo="${1:?usage: ./deploy.sh topology/<site>.yml}"
python3 generate.py "$topo"
lab=$(python3 -c 'import sys, yaml; print(yaml.safe_load(open(sys.argv[1]))["lab_name"])' "$topo")

bash "build/$lab/pre-deploy.sh"
containerlab deploy -t "build/$lab/lab.clab.yml" --reconfigure
bash "build/$lab/post-deploy.sh"
