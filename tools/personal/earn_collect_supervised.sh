#!/bin/bash
# Runs the results-document collector and RESUMES it (after a 5 minute cool-down, at most 12 times) only when it stopped for transient errors ("stopping after repeated errors").
# A block (HTTP 401/403/429) or a non-document page is never retried. The last line of collector.log ('done N' or the stop reason) is what earn_pipeline.py reads.
cd "$(dirname "$0")/../.." || exit 1
LOG="$HOME/Library/Application Support/TrendRadar/private-data/research/nse-results-docs/collector.log"
for i in $(seq 1 12); do
  backend/.venv312/bin/python tools/personal/nse_results_docs_sync.py >> "$LOG" 2>&1
  last=$(tail -1 "$LOG")
  case "$last" in
    "stopping after repeated errors") echo "$(date +%H:%M:%S) transient stop, cooling down (attempt $i)" >> "$LOG"; sleep 300;;
    *) exit 0;;
  esac
done
echo "stopping after repeated errors" >> "$LOG"
