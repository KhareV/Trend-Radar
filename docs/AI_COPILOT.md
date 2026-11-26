# TrendRadar AI copilot (Groq) — design, setup, evidence and limits

Status (10 Nov 2026): **LIVE-VERIFIED, PARTIALLY FUNCTIONAL.** With the owner's own key and grant, `./trendradar ai test --yes-contact-groq` returns status OK, and the Ask page answers real questions
about the real 499-stock scan (compare two stocks, screen a sector, explain a stock, news). Verified live: the real `/models` list, model `openai/gpt-oss-120b`, real read-only tool calls, server-rendered findings, the
unverified-prose screening, and the UI at 390 and 1440 px (axe clean, no external requests, no key in the page). **Not measured:** reliability over many questions, answer quality, latency distribution. Machine-readable
status of every original requirement: `docs/requirements-matrix.json`.

### What the first live runs found (all repaired and regression-tested)
1. **Gzip responses.** Groq answers `Content-Encoding: gzip`. An earlier client rebuilt the response from already-decoded bytes but kept the header, so httpx decoded twice ("incorrect header check"). The client now asks for
   `identity`, reads the body RAW with a hard byte cap and a wall-clock limit, decodes gzip/deflate itself with a bounded decompressor (no layered encodings, no trailing data) and rebuilds headers from the raw bytes.
2. **`tool_use_failed`.** Asked for a JSON answer while tools are offered, gpt-oss sometimes answers by "calling a tool named json" and Groq rejects it (HTTP 400). After evidence exists, the retry offers no tools so the model
   answers in plain text, which gets the same validation as any answer. The prompt now says never to call such a tool. This costs one extra small request on many questions.
3. **Over-cautious local limiter.** The local token estimate was 2-3x too high and a rejected request left its estimate behind, so back-to-back questions were refused ("quota used up") while the provider had thousands of tokens
   left. The client now uses the provider's own `x-ratelimit-remaining-tokens` (sent on every response, errors included) as the authority, waits for the refill when it is short, and keeps the local estimate only before the first response.
4. `ai test` printed a raw traceback on provider errors; it now prints a stable code and says whether the key, the grant or the connection is at fault.

**Observed on this account:** models offered include `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `openai/gpt-oss-safeguard-20b`, `qwen/qwen3.8-27b` (no Llama text model); limits 1,000 requests/day and 8,000 tokens/minute;
a question used 2-5 requests and about 1.7K-6.2K tokens (the compare and explain questions needed extra rounds), so expect roughly 1-2 questions a minute and a pause when several are asked in quick succession.

## 1. What it is
Ask TrendRadar (`/ask`) answers questions about **your saved NSE scan** with four modes: Discover, Investigate, Explain, Monitor, plus an optional context box. Groq's model proposes tool calls; the
backend validates and runs them against ONE pinned, verified generation per question and returns compact facts with reference ids. The model then writes one JSON answer. Its **findings are only
citations** (`T2.composite_score`); the server writes each finding's sentence from the cited stored value (subject, label, unit). The model's own words (summary, interpretation, gaps) are shown in separate
areas labelled unverified. The server removes a whole item that contains a link or address (also defanged or look-alike forms), instruction-like text, a credential, advice or forecast wording, a figure with a unit
or above 20 that the evidence does not contain, or a size word with no matching figure. This screen is best effort (spelled-out numbers, for example, pass): that is why the text stays labelled unverified.
An answer whose citations all fail is refused; news items are never findings and appear in a separate "third-party news (unverified)" area with their provenance.

It cannot trade, change a score, read files, open URLs, run SQL or code, or use any tool that is not on the allow-list (`backend/app/copilot/tools.py`). It does not make forecasts: none exist (see Forecasts).

## 2. Setup (you do this; nothing is sent until you do)
```
./trendradar ai status                     # offline: what is and is not set up
./trendradar ai setup                      # key typed into a HIDDEN prompt; stored in ~/Library/Application Support/TrendRadar/secrets/groq.env (0700 dir, 0600 file)
./trendradar ai allow-data --confirm       # records YOUR decision to send derived summaries of your scan to Groq (prints the exact statement first)
./trendradar ai test --yes-contact-groq    # ONE bounded live check: lists your account's models, picks one, answers one question with real tools, prints token usage
./trendradar ai revoke [--remove-key]      # immediate
```
Do not paste the key into a chat or onto a command line. The key is read only by the backend, only from that file (never from the environment, the browser, a NEXT_PUBLIC_ variable, a log or an API
response). The two grants are separate: the saved-data grant lets you keep and view the data; the AI grant lets summaries leave the machine. Deleting `ai-data-grant.json` revokes at the next request.

What is sent to Groq: your question, your optional context, and the tool results the question needs (scores, prices, sector counts, provider summary ratios) — about 2–3K tokens per answer. Never your
key, files, full price history or anything else. Groq's own retention terms apply; read them before allowing.

## 3. Model facts (checked against Groq's documentation on 10 Nov 2026)
* `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` were **shut down for free and developer accounts on 16 Aug 2026** (replacements: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`; the Qwen preview is also offered). The
  models page still lists them. The `groq/compound*` models are scheduled for shutdown on 21 Sep 2026. The code refuses all of them.
* So a **non-Llama fallback is almost certainly required** for a free account. `choose_model` prefers a Llama model if the account's own `/models` list offers a current one, then gpt-oss-120b, gpt-oss-20b, Qwen. The
  model is configuration (`GROQ_MODEL`), never code. Whether a given model calls tools reliably is only known after `ai test`.
* Free-tier limits published for the gpt-oss/Qwen models: 30 requests/minute, 1,000 requests/day, **8,000 tokens/minute**, 200,000 tokens/day (the page is ambiguous about which plan the table shows; your Limits page
  is authoritative). The client keeps a local window under these, honours `Retry-After` (max 20 s wait), never retries a second 429, and reports "quota used up for now" instead of blocking. A real two-round turn on the
  499-stock scan measures ~2.3K tokens, so about 2–3 questions a minute.
* Tool calling follows Groq's documented local tool-calling format; Groq advises 3–5 tools per request, so a router gives each question at most 6 of the 7 tools. An invalid tool call (HTTP 400 `failed_generation`)
  is retried once at temperature 0, then reported.
* The code never chooses a paid model by name and never upgrades anything, but it **cannot see your account tier**: `/models` carries no pricing, and the local token window assumes the free limits. On a paid (Developer)
  key the same requests would be billed. There is no background AI polling.

## 4. Safety model (enforced in code)
Tool name allow-list; strict argument validation (unknown keys, types, ranges, lengths); ticker resolution by the backend; ≤ `GROQ_MAX_TOOLS_PER_TURN` executions and ≤ `GROQ_MAX_TOOL_ROUNDS` rounds, the last round
has no tools; duplicate calls are refused; results truncated; text from any source is sanitised and treated as data. Questions containing secrets or personal data are refused **before** any request. The AI grant is re-checked before EVERY provider HTTP attempt (retries included) and the saved-data grant before every tool runs, so revoking either stops the next step. A question gets one pinned scan, one overall deadline (100 s, applied to each request's timeout and waits), and draws on one process-wide free-tier window (per process: `ai test` is a separate process). Malformed provider payloads become a refusal, never an answer or a crash. Fixed host
(`api.groq.com`), HTTPS, redirects off, no proxy or CA settings read from the environment, a response body is cut off and refused once it exceeds 1 MB while it arrives. The POST refuses cross-site and non-JSON requests, on top of the workstation's capability-header/host/origin middleware. The original v1 `entry_signal` wording and stop levels are not
exposed to the model. Why findings are rendered rather than validated: checking that the numbers in a model-written sentence appear in the evidence cannot tell whether the sentence is true (subject swapped, comparison reversed, direction
wrong, no number at all). So the model cannot author a finding. A finding with a missing, malformed or non-existent citation is dropped and counted ("2 citations could not be matched"). Comparisons and
explanations are the model's interpretation and are labelled as such. A figure in prose must restate a numeric evidence figure (as stored, as a percentage of a stored fraction, or in crore); this is a coincidence-prone check by nature (R-AI-05), which is why prose is never presented as a finding. An answer with no tool evidence at all is refused.

## 5. News and announcements — evaluated, nothing connected
| Source | Finding | Status |
|---|---|---|
| NSE / BSE corporate announcements | Public web endpoints, not licensed APIs; automated extraction is restricted by their terms; no stable documented contract | Not scraped |
| Issuer investor-relations feeds | Legitimate and primary, but per-company and heterogeneous; needs a per-issuer allow-list | Not built |
| Licensed news / filings API | Needs your account, an entitlement for local storage and AI processing, and a cost decision | Awaiting you |
| Google Search / Gemini grounding | Groq models have no Google access; Gemini not selected; a snippet is a lead, never proof; using a model to bypass scraping limits is not acceptable | Rejected for now |
| Groq browser-search tool | Preview-grade retrieval model, separate from inference, its own terms and quota; not a TrendRadar source | Not evaluated live |

The `news_search` tool exists behind a `NewsProvider` interface and answers `NO_NEWS_SOURCE_CONFIGURED`; the assistant is instructed (and the page shows) that there is then no news to report. When you pick a source,
implement `NewsProvider` for it, mark each item `PRIMARY_FILING`, `SECONDARY_REPORT` or `UNVERIFIED_LEAD`, record its terms. The tool sanitises text (instruction-like text is replaced), only https links are carried, and the UI shows items
in the separate unverified area; a PRIMARY_FILING styling and any claim-level verification of news content have NOT been built.

## 6. Event intelligence and news-aware scoring — design only (deliberately not built)
Without a real event source there is nothing real to classify; a materiality calculator fed invented inputs would be another fixture demonstration. The design to follow once a source exists:
* **Event record:** source, issuer/listing, document type, publisher and issuer, publication and exchange-dissemination time, event time, retrieval time, earliest availability, revision, content hash, rights, verification, offsets.
* **Lifecycle:** DISCOVERED → SOURCE_LINKED → ENTITY_RESOLVED → FACTS_EXTRACTED → VERIFIED / DISPUTED / INSUFFICIENT_EVIDENCE → PUBLISHED_WHERE_ALLOWED → UPDATED / SUPERSEDED / WITHDRAWN; syndicated copies are one source.
* **Materiality (contracts):** value ÷ trailing revenue, ÷ order book, share of a joint contract, duration, binding vs conditional, new vs previously disclosed, counterparty, financing needs, cancellation risk, price reaction
  after dissemination. A missing denominator stays UNKNOWN; there is no default.
* **Scoring:** the frozen v1 composite stays the baseline and is never edited. Event variables form a separate assessment. Any combined score is an experiment run through P15–P18 (first-public-availability timestamps, tradable
  timestamps, sector- and benchmark-relative returns, costs, chronological out-of-sample tests, ablations against v1 and plain momentum, multiple-testing control, negative controls). Until it demonstrably beats v1 it is not
  default and is labelled experimental. **There is no "positive article = +N points" rule and there never will be.** If the history is inadequate the result is INSUFFICIENT_EVIDENCE.

Features considered and rejected for now (no evidence of benefit without data): headline sentiment scoring, an LLM-generated confidence percentage, generated price targets, automatic daily web searches for all 499 stocks.

## 7. What is verified and what is not
Verified (scripted provider, no network): configuration and key handling (including symlink and permission refusals), grant logic and mid-question revocation, model choice rules, the HTTP client (429, 401, 400, 5xx,
redirects, key placement, oversized and malformed payloads, shared window), tool validation, tool facts equal to the saved v1 records and every fact labelled, routing, the loop bounds, server-rendered findings with a
table of adversarial citations and prose (fabricated sentences, wrong numbers, link and injection variants), no request without key/grant/clean input, and the Ask page in a browser: not-set-up state and its real POST
path through the proxy, plus the answer, rate-limited, empty and network-error states with hostile and very long mocked text at phone and desktop widths (no script execution, no overflow, axe clean). A scripted turn over a copy of the real 499-stock generation measured ~2.3K tokens (tool results are cut at fact boundaries to 2,400 characters each).
**Not verified:** that any Groq model calls these tools reliably or writes the required JSON; real latency and 429 behaviour; answer quality; live news. **A scripted mock is not Groq.** Run `./trendradar ai test --yes-contact-groq`
after setup, and report the output.

## 8. Cost
Software: none. Groq free tier: no charge within the limits above; if the quota is exhausted the assistant says so. No paid service is enabled by this code. Retrieval sources, if you add one, have their own costs.
