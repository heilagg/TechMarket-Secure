#!/usr/bin/env bash
# OWASP ZAP baseline scan (passive scan plus spider) of a running TechMarket instance.
# Needs Docker. Reports are written to ./reports (HTML and JSON).
#   ./scripts/zap_baseline.sh                       # scans http://host.docker.internal:8000
#   ./scripts/zap_baseline.sh http://host.docker.internal:8084   # scan through the WAF
set -euo pipefail
TARGET="${1:-http://host.docker.internal:8000}"
mkdir -p reports && chmod 777 reports
docker run --rm -v "$(pwd)/reports:/zap/wrk:rw" -t ghcr.io/zaproxy/zaproxy:stable \
  zap-baseline.py -t "$TARGET" -r zap-report.html -J zap-report.json -I
echo "Reports: reports/zap-report.html, reports/zap-report.json"
