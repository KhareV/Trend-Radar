#!/bin/zsh
SP=/private/tmp/claude-501/-Users-Home-Downloads-trendradar-milestone-1-Trend-Radar/8c7ace59-c0a0-43b0-b216-3391e386eaa0/scratchpad/sim
cd /Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/frontend
export AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 NODE_OPTIONS="--require $SP/hook.cjs"
CFGS=(playwright.config.ts playwright.prod-flagoff.config.ts playwright.v2-assistant-flagoff.config.ts playwright.v2-assistant.config.ts playwright.v2-browser.config.ts playwright.v2-candidates.config.ts playwright.v2-event-study.config.ts playwright.v2-knowledge.config.ts playwright.v2-lab.config.ts playwright.v2-monitor.config.ts playwright.v2-ops-flagoff.config.ts playwright.v2-relationships.config.ts playwright.v2-replay.config.ts playwright.v2-research.config.ts playwright.v2-unit.config.ts)
for entry in control:3600000 d100:8640000000 d400:34560000000; do
  name=${entry%%:*}; off=${entry##*:}; mkdir -p $SP/fe-$name
  for c in $CFGS; do
    extra=(); [[ $c == *unit* ]] && extra=(--workers=4)
    TR_SIM_OFFSET_MS=$off npx playwright test -c $c --output=$SP/fe-$name/art-$c $extra > $SP/fe-$name/$c.log 2>&1
    echo "$name $c exit=$? $(grep -E '^\s+[0-9]+ (passed|failed|skipped|flaky)' $SP/fe-$name/$c.log | tr -s ' ' | tr '\n' ';')" >> $SP/fe-sweep.status
  done
done
echo SWEEP-DONE >> $SP/fe-sweep.status
