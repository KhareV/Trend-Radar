# Free multi-provider AI — eligibility record, policy and commands (verified 10-11 Nov 2026)

**Rule: ₹0, no billing, ever.** Enforced in code (`backend/app/copilot/zero_cost.py`, `providers.py`, `usage.py`), not by trust in a provider's marketing. Fail closed: a model is used only when it can be
positively established as free for the owner's account; a billing demand (HTTP 402) switches that provider off for the UTC day, is never retried, and nothing is upgraded or routed around.

## Eligibility record (what official documentation said on the verification date; nothing here was contacted live except Groq)
| | Groq | Cloudflare Workers AI | OpenRouter | NVIDIA Build |
|---|---|---|---|---|
| Role | primary, **live-verified** | free fallback | reserve fallback | **evaluation only, never automatic** |
| Free allowance | observed on the owner's account: 1,000 requests/day, 8,000 tokens/minute, ~200K tokens/day | 10,000 Neurons/day (UTC reset); beyond it requests **fail, they are not billed** | `:free` models: 20 requests/minute and **50/day** unless 10+ credits were ever bought (never done) | none usable for ongoing use |
| Payment method needed? | not for the free tier | not stated on the pricing page | not stated; a negative balance can return 402 even for free models | enterprise licence for production use |
| Model eligibility rule | not a model Groq has retired (Llama 3.x, Compound); limits far above the free tier (over 30K tokens/minute) switch it off | **an allow-list** (`gpt-oss-120b`, `gpt-oss-20b`, `glm-4.7-flash`), canonical lower-case ids only, never a model Cloudflare lists as paid-only (Kimi K2.6/K2.7, GLM-5.x, DeepSeek-V4.x on 10 Nov), not deprecated, and the owner's no-billing attestation (bound to the key, renewed every 90 days) | the catalogue itself must show a plain `:free` id (no `:online`/`:nitro` variants), EVERY priced component 0, and tool support; routers (`openrouter/*`) refused; the answering model must still be `:free` | n/a |
| Models | `openai/gpt-oss-120b` (chosen from the account's own list; no Llama offered) | candidates `@cf/openai/gpt-oss-120b`, `gpt-oss-20b`, `@cf/zai-org/glm-4.7-flash`; Nemotron 3 120B excluded (deprecation 20 Nov 2026); the catalogue is checked when reachable | chosen from the live catalogue; none selected until the owner adds a key | Nemotron endpoints are only an option to inspect |
| Tool calling | verified live | **unconfirmed** by the docs read (compatibility page does not mention it) | `tools` must be in the model's `supported_parameters` | n/a |
| Retention / training | Groq's terms apply (not re-read) | **not verified** | **not verified; free models may log prompts** | n/a |
| Data grant | the owner's existing Groq grant | **its own grant** (`ai-data-grant-cloudflare.json`) | **its own grant** | never |
| Status | `VERIFIED_LIVE_AI` | `READY_AWAITING_FREE_KEY` | `READY_AWAITING_FREE_KEY` | `NOT_ELIGIBLE_FOR_AUTOMATIC_USE` |

**NVIDIA determination.** NVIDIA's documentation limits free hosted endpoints to prototyping, research, development and testing and requires an AI Enterprise licence for production use. A workstation that
calls an endpoint every day is not something I can establish as permitted at zero cost, so it is not in the fallback chain, and no trial was started or call made.

**Never established, so never assumed:** Cloudflare/OpenRouter tool-calling reliability, retention terms, and which Cloudflare models are free on YOUR account. `./trendradar ai test --provider cloudflare` discovers and tests; until then nothing is claimed.

## Router (policy is data in `router.py`)
CLASS A deterministic ("composite score of X", "top 5 by score") → answered **locally with no model** (works with no AI configured). CLASS C normal research → Groq, then Cloudflare, then OpenRouter. CLASS D multi-document /
contract / thesis → Groq, then OpenRouter, then Cloudflare. CLASS B (light extraction, used by a future news pipeline) → Cloudflare first. A provider is planned only if READY: key + its own grant + attestation +
allowance left today. A provider that failed more than half of its recent requests is demoted. Failover re-runs the read-only tools for the next provider (idempotent, no writes) and transfers only what that provider's grant allows.
Identical questions are served from a 10-minute cache (no quota). **Not implemented:** CLASS E second-opinion cross-checks and size-aware small-model routing; there is no news-extraction pipeline to route yet.

## Optional local inference (evaluated, not installed)
This Mac: Apple M5, 16 GB RAM, ~62 GB free disk. A 3-8B model in 4-bit (about 2-5 GB of memory) is feasible with MLX or Ollama; larger models would pressure memory. Nothing was downloaded or installed, because
it is optional, would use disk and heat, and has no measured value here yet. It would suit light classification when no cloud quota is left. The application does not need it.

## Commands (keys are typed into hidden prompts; nothing is sent without your explicit steps)
```
./trendradar ai providers                                   # state and today's usage of every provider (offline)
./trendradar ai setup --provider openrouter                 # attest no billing, then type the key (hidden)
./trendradar ai allow-data --provider openrouter --confirm  # this provider's OWN data grant
./trendradar ai test --provider openrouter --yes-contact    # one bounded live check
./trendradar ai setup --provider cloudflare                 # also asks for the account id
./trendradar ai test --provider all-free --yes-contact      # every ready provider, one small question each
./trendradar ai revoke --provider cloudflare --remove-key
```
Get a free key only from the provider's own site, with NO payment method added. If a provider ever shows a card or credit purchase step, stop: it stays disabled.

## Proof of enforcement (tests, `backend/tests/test_free_router.py`)
Paid/unverified/router models are refused before any request; a paid sibling of a free model is never named; routing options (`models`, `provider`, `route`, `plugins`…) are forbidden; Cloudflare paid-only and
deprecated models are refused; a 402 switches the provider off and it is not contacted again; a provider without its own grant is never contacted (the Groq grant does not count); daily allowances stop use locally; failover
never calls a disabled or ungranted provider. These are protocol tests with scripted transports: **Cloudflare and OpenRouter have never been contacted.**

## Hardening after the independent review (11 Nov 2026; first review FAIL, repaired)
* **Enforced on every request, not by convention:** the request body may contain only `model, messages, temperature, max_tokens, tools, tool_choice`; tools must be plain functions; `tool_choice` only `auto`/`none` (a plugin, router, fallback list or
  provider-side tool cannot be sent). A reported non-zero `usage.cost`, an answering model that is not `:free`, or a rate limit far above the free tier switches the provider off. HTTP 402/403/429 bodies that mention payment, billing, upgrade, credits
  or Cloudflare code 4006 are treated as billing demands (provider off for the UTC day).
* **Grants:** each provider has its own scan-summary grant AND its own **news grant** (`./trendradar ai allow-news --provider X --confirm`): news headlines, publishers, dates and links go to a provider only with that grant, which also warns that free tiers may retain or train on prompts.
* **News rights are default-deny and read at use time:** an imported document is NOT available to any AI unless you pass `--ai-ok`; a re-import with the flag off withdraws it; a feed's permission lives on the feed record, so withdrawing it removes its old items from AI use.
* **Feeds:** UTF-8 only, DOCTYPE/ENTITY refused, bounded text, a 30-second wall-clock limit, hosts that are or resolve to private/loopback/link-local addresses refused, hostile dates ignored, one bad feed never aborts the rest.
* **Ledger:** corrupt or hostile usage files are sanitised, writes are merged under a file lock across processes, a switch-off survives restarts, and a failed save never loses an answer.
* **Known limits:** a DNS answer can change between the host check and the connection; mapping news to a company is conservative but heuristic (all items are labelled unverified leads); Cloudflare and OpenRouter have still never been contacted.
