# Codex model routing for TrendRadar

This developer workflow is separate from P00–P21 implementation. The canonical [progress register](IMPLEMENTATION_PROGRESS.md), [master plan](MASTER_IMPLEMENTATION_PLAN.md), standalone phase prompt and owner acceptance gates govern every phase. The launcher validates a requested phase and never chains to the next one.

## Start a future phase

After the predecessor is marked `ACCEPTED` with owner acceptance `YES` in the progress register:

```sh
./tools/codex-phase P01 --dry-run
./tools/codex-phase P01
```

The launcher reads the sibling package manifest and the exact standalone prompt. It checks one unique prompt per phase, the editable [policy](../.codex/model-routing.json), the installed Codex model catalog, and the progress register. A live start fails if prerequisites or the requested phase status block it. `--dry-run` displays the route and any gate blockers without launching. It passes `--model` and `-c model_reasoning_effort=...` to the interactive Codex CLI; user authentication, MCP, sandbox and approval settings are inherited. It does not alter an active session. Do not use the launcher to resume an interrupted phase blindly: review current work and follow the package's continuation guidance.

## Roles and usage controls

| Role | Default | Use |
|---|---|---|
| Primary | GPT-6.1 Sol Medium; High for complex phases | Owns edits, integration, tests and phase report; GPT-6 Sol fallback when catalog lacks 6.1 Sol |
| `tr_explorer` | GPT-6 Luna Medium | Small read-only mapping, test discovery or log summary |
| `tr_implementer` | GPT-6.1 Sol Medium | Only a clearly independent, authorized slice; primary integrates |
| `tr_quant_reviewer_sol`, `tr_critical_reviewer_sol`, `tr_security_reviewer` | GPT-6.1 Sol High | Focused read-only review |
| `tr_quant_reviewer`, `tr_critical_reviewer` | GPT-6 Astra High | Genuinely difficult review only when explicitly enabled and available |

`.codex/config.toml` sets the project default and caps auxiliary threads at two. Each `.codex/agents/*.toml` is a native custom agent. The policy's `delegation.enabled=false` disables reviewer suggestions in launcher output; `.codex/config.toml` `agents.enabled=false` disables native subagent tools entirely. `delegation.expensive_reviewers=false` remains the global default. P12 alone sets `expensive_reviewer=true` for one final independent Astra High adversarial review of financial methodology, cross-source consistency, point-in-time integrity and contextual evidence, under the owner's 1 Nov 2026 authorization. Sol/Sol High still handle implementation and regular verification. If Astra is absent from the native session or rejected at runtime, use `tr_critical_reviewer_sol` / Sol High and record the actual model in the P12 report. The launcher merely suggests a reviewer and never spawns one; its CLI catalog check does not prove account entitlement. Do not start a nested Codex CLI process. No reviewer is mandatory merely because a phase is High. Do not run redundant agents. Static custom-agent model files cannot dynamically fall back at spawn time; choose the matching `_sol` role if Astra is unavailable. If a primary model is missing from the CLI catalog, the launcher chooses the next listed supported model and prints the substitution. A runtime entitlement or rate-limit rejection stops that reviewer attempt; do not repeatedly retry or bypass limits.

The policy has one entry for each P00–P21 ID from the manifest. Edit `effort`, `model_class`, `rationale` or model candidate order there without changing the script. Normal product phases use Medium; rights, market data, scan correctness, quant, PIT research, AI and release verification use High. `AGENTS.md` instructs the primary to keep writes coordinated and wait for delegated findings. The phase prompt and actual risk always outrank a routing hint.

## Verified local environment (30 Oct 2026)

Codex CLI `0.166.0`, logged in using ChatGPT. `codex debug models` lists `gpt-6.1-sol`, `gpt-6-sol`, `gpt-6-luna`, `gpt-6-astra`, and `gpt-6.1-terra`. The first four support the configured Medium/High efforts; Luna supports Low/Medium/High. A listed model and ChatGPT login do **not** prove Plus entitlement, remaining usage, or successful future launch. No API key, API billing, subscription change, provider setting or account grant was added. The user config at `~/.codex/config.toml` was not modified. Project-scoped config is loaded for a trusted project; this checkout was listed as trusted in user config. New project config/agents may require a new Codex session to be picked up; the current session's model is unaffected.

Official OpenAI documentation: [project config](https://learn.chatgpt.com/docs/config-file/config-reference), [native subagents and custom agent schema](https://learn.chatgpt.com/docs/agent-configuration/subagents), [developer commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli). The installed CLI help and model catalog were checked directly. See [P00](phase-reports/P00.md) for the implementation baseline; routing does not mark P00 accepted.

## Local verification

- Python 3.9 launcher syntax and JSON policy load: PASS; native TOML files parse with Python 3.11 `tomllib`: PASS.
- `codex debug prompt-input 'configuration validation only'` exit 0; no model turn started. `codex --strict-config debug ...` is unsupported by this CLI subcommand, so it was not used as a validation gate.
- All 22 manifest IDs have exactly one matching standalone prompt and one policy entry: PASS.
- `python3 -m unittest tools/test_codex_phase.py`: 5 PASS, including ambiguous/missing prompt, fallback and acceptance gate tests.
- `./tools/codex-phase P00|P04|P09|P15|P19|P21 --dry-run`: all exit 0 and print route; all correctly report their current progress gates as blocked. No model session launched.
- Unknown P99 exits 2. A synthetic catalog lacking 6.1 Sol selects GPT-6 Sol and prints substitution; a catalog lacking both exits 2 without launch.
- No live model launch test was done, so runtime entitlement and exact interactive start remain unverified. No API or production operation was triggered.


## 4 November 2026 — P17 final technical gate

P17 used bounded Luna tracing, Sol implementation, independent Sol High quant/security/UX and final fallback. One owner-authorized focused Astra review produced findings but hit usage limits before verdict; it is INCOMPLETE, not PASS. Sol High independently completed the fallback on repaired source. General expensive-review defaults were not changed; this session authorization does not enable future Astra use or P18.
