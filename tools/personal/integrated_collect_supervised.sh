#!/bin/bash
# Collects the NSE integrated-filing lists (all securities) and then the filings' XBRL documents. Retries (after a 5 minute cool-down, at most 12 times) ONLY after transient errors; a refusal (HTTP 401/403/429),
# a non-JSON/non-document response or any other stop is final. Progress and the last status line go to private-data/research/integrated-collect.log.
cd "$(dirname "$0")/../.." || exit 1
LOG="$HOME/Library/Application Support/TrendRadar/private-data/research/integrated-collect.log"
PY=backend/.venv312/bin/python
for stage in lists docs; do
  for i in $(seq 1 12); do
    if [ "$stage" = lists ]; then $PY tools/personal/nse_integrated_sync.py >> "$LOG" 2>&1; else $PY tools/personal/nse_results_docs_sync.py >> "$LOG" 2>&1; fi
    last=$(tail -1 "$LOG")
    case "$last" in
      *'"stopped": null'*|done*) echo "$(date +%H:%M:%S) stage $stage complete" >> "$LOG"; break;;
      *REPEATED_ERRORS*|"stopping after repeated errors") echo "$(date +%H:%M:%S) stage $stage transient stop, cooling down (attempt $i)" >> "$LOG"; sleep 300;;
      *) echo "$(date +%H:%M:%S) stage $stage STOPPED (not retried): $last" >> "$LOG"; exit 2;;
    esac
  done
done
echo "$(date +%H:%M:%S) ALL STAGES COMPLETE" >> "$LOG"
