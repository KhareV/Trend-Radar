#!/bin/zsh
SP=/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/sim
cd /Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/frontend
export AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 NODE_OPTIONS="--require $SP/hook.cjs"
S=$SP/fe-final.status; rm -f $S; mkdir -p $SP/fx
MOCKED=(playwright.config.ts playwright.prod-flagoff.config.ts playwright.v2-assistant-flagoff.config.ts playwright.v2-assistant.config.ts playwright.v2-browser.config.ts playwright.v2-candidates.config.ts playwright.v2-event-study.config.ts playwright.v2-knowledge.config.ts playwright.v2-lab.config.ts playwright.v2-monitor.config.ts playwright.v2-ops-flagoff.config.ts playwright.v2-relationships.config.ts playwright.v2-replay.config.ts playwright.v2-research.config.ts playwright.v2-unit.config.ts)
CHANGED=(playwright.config.ts playwright.v2-assistant.config.ts playwright.v2-monitor.config.ts)
run() { # name offset_ms config
  extra=(); [[ $3 == *unit* ]] && extra=(--workers=4)
  TR_SIM_OFFSET_MS=$2 TR_SIM_OFFSET_S=$(( $2 / 1000 )) npx playwright test -c $3 --output=$SP/fx/art-$1-$3 $extra > $SP/fx/$1-$3.log 2>&1
  echo "$1 $3 exit=$? $(grep -E '^\s+[0-9]+ (passed|failed|skipped|flaky)' $SP/fx/$1-$3.log | tr -s ' ' | tr '\n' ';')" >> $S
}
for c in $MOCKED; do run control 3600000 $c; done
for c in $CHANGED; do run d100 8640000000 $c; done
for c in $MOCKED; do run d400 34560000000 $c; done
# live suites: server application clocks AND browser/worker shifted together
for base in playwright.v2-assistant-live playwright.v2-ops-live playwright.v2-ops playwright.v2-lab-live playwright.v2-replay-live playwright.v2-event-study-live playwright.v2-candidates-live playwright.v2-monitor-live; do
  tmp=playwright.zz-shift-${base#playwright.}.config.ts
  python3 - "$base.config.ts" "$tmp" "$base" <<'PY'
import sys,re
src,dst,base=sys.argv[1:]
SP="/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/sim"
s=open(src).read()
runner = "serve_shifted_monitor.py" if base.endswith("monitor-live") else "runshifted.py"
if base.endswith("monitor-live"):
    s=s.replace('../backend/.venv312/bin/python tests/v2/serve_monitor_fixture.py', f'../backend/.venv312/bin/python {SP}/serve_shifted_monitor.py')
else:
    s=s.replace("../backend/.venv312/bin/python tests/", f"../backend/.venv312/bin/python {SP}/runshifted.py tests/")
s=re.sub(r'PYTHONPATH: "\.\./backend"', f'PYTHONPATH: "../backend:{SP}/site", TR_SIM_OFFSET_S: process.env.TR_SIM_OFFSET_S ?? "0"', s)
open(dst,"w").write(s)
PY
  for entry in control:3600000 d400:34560000000; do run "live-${entry%%:*}" ${entry##*:} $tmp; done
  rm -f $tmp
done
unset NODE_OPTIONS
echo FINAL-DONE >> $S
