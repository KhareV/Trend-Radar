# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p19-states.spec.ts >> validation: named visible errors with focus, raw drafts preserved, and nothing is sent
- Location: tests/v2-assistant-browser/p19-states.spec.ts:23:5

# Error details

```
Error: expect(received).toBe(expected) // Object.is equality

Expected: "ask-as-of"
Received: ""
```

# Page snapshot

```yaml
- generic [ref=e1]:
  - complementary "Data provenance" [ref=e2]:
    - generic [ref=e3]:
      - generic [ref=e4]:
        - strong [ref=e5]: "Source:"
        - text: UNVERIFIED · v1 data
      - generic [ref=e6]:
        - strong [ref=e7]: "Market session:"
        - text: Unknown
      - generic [ref=e8]:
        - strong [ref=e9]: "Generation:"
        - text: Unverified
      - generic [ref=e10]:
        - strong [ref=e11]: "Coverage:"
        - text: Unverified
      - generic [ref=e12]:
        - strong [ref=e13]: "Method:"
        - text: legacy_v1 (unverified run)
  - link "Skip to main content" [ref=e14] [cursor=pointer]:
    - /url: "#main-content"
  - navigation [ref=e15]:
    - generic [ref=e16]:
      - link "TrendRadar Momentum" [ref=e17] [cursor=pointer]:
        - /url: /
        - generic [ref=e24]: TrendRadar
        - generic [ref=e25]: Momentum
      - generic [ref=e26]:
        - link "Watchlist" [ref=e27] [cursor=pointer]:
          - /url: /watchlist
        - link "View source on GitHub" [ref=e31] [cursor=pointer]:
          - /url: https://github.com/abeer555/Trend-Radar
  - navigation "Primary" [ref=e34]:
    - generic [ref=e35]:
      - link "Market" [ref=e36] [cursor=pointer]:
        - /url: /
      - link "Discover" [ref=e37] [cursor=pointer]:
        - /url: /#discover
      - link "Advanced screen" [ref=e38] [cursor=pointer]:
        - /url: /#advanced-screener
      - link "Sectors" [ref=e39] [cursor=pointer]:
        - /url: /sectors
      - link "Compare" [ref=e40] [cursor=pointer]:
        - /url: /compare
      - link "Watch" [ref=e41] [cursor=pointer]:
        - /url: /watchlist
      - link "Methodology" [ref=e42] [cursor=pointer]:
        - /url: /docs
      - link "Ask TrendRadar" [ref=e43] [cursor=pointer]:
        - /url: /ask
      - generic "Research history requires approved point-in-time data" [ref=e44]: Research · unavailable
      - button "Compact tables" [ref=e45] [cursor=pointer]
  - main [ref=e46]:
    - generic [ref=e47]:
      - generic [ref=e48]:
        - heading "Ask TrendRadar" [level=1] [ref=e49]
        - paragraph [ref=e50]: An optional research assistant. Ask a question, review the inspectable read-only plan it compiles, run it, and read an answer in which every claim is labelled, sourced, time-stamped and set against what contradicts it or is missing.
      - generic [ref=e51]:
        - note [ref=e52]: Optional research assistant over SYNTHETIC fixtures. It retrieves and labels evidence; it is not investment advice, a recommendation, a forecast or a probability. No external AI provider is active and none can be configured here.
        - paragraph [ref=e53]:
          - generic [ref=e54]: SYNTHETIC FIXTURES
          - generic [ref=e55]: Local mock model (deterministic, offline)
          - generic [ref=e56]: "External providers: OFF"
          - generic [ref=e57]: Online
      - status [ref=e58]: "1 problem to fix. First: As-of instant must be an ISO instant WITH an explicit offset, for example 2026-10-30T10:00:00Z or 2026-10-30T15:30:00+05:30 (no offset, date-only and numeric timestamps are rejected)."
      - alert [ref=e59]
      - region [ref=e60]:
        - heading "Ask" [level=2] [ref=e61]
        - paragraph [ref=e62]: "Step 1 of 3: describe the question. Step 2: review the plan. Step 3: run it."
        - form "Ask TrendRadar" [ref=e63]:
          - alert [ref=e64]:
            - paragraph [ref=e65]: "1 problem needs fixing before the plan can be built:"
            - list [ref=e66]:
              - listitem [ref=e67]:
                - link "As-of instant must be an ISO instant WITH an explicit offset, for example 2026-10-30T10:00:00Z or 2026-10-30T15:30:00+05:30 (no offset, date-only and numeric timestamps are rejected)." [ref=e68] [cursor=pointer]:
                  - /url: "#ask-as-of"
          - generic [ref=e69]:
            - generic [ref=e70]: Primary research question
            - paragraph [ref=e71]: "Required. 24 of 1000 characters. Do not include credentials or personal data: the server rejects them and does not store or echo them."
            - textbox "Primary research question" [ref=e72]: Which names screen well?
            - paragraph [ref=e73]
          - group "Task mode" [ref=e74]:
            - generic [ref=e76]:
              - generic [ref=e77]:
                - radio "Discover Screen the pinned scan generation with a typed rule and examine the top results. Sector filters apply here only." [checked] [ref=e78]
                - generic [ref=e79]:
                  - generic [ref=e80]: Discover
                  - generic [ref=e81]: Screen the pinned scan generation with a typed rule and examine the top results. Sector filters apply here only.
              - generic [ref=e82]:
                - radio "Investigate Collect evidence, financials, events and public sources for up to 5 named securities." [ref=e83]
                - generic [ref=e84]:
                  - generic [ref=e85]: Investigate
                  - generic [ref=e86]: Collect evidence, financials, events and public sources for up to 5 named securities.
              - generic [ref=e87]:
                - radio "Explain Explain what the retrieved evidence says about up to 3 named securities, separating documented facts from interpretation." [ref=e88]
                - generic [ref=e89]:
                  - generic [ref=e90]: Explain
                  - generic [ref=e91]: Explain what the retrieved evidence says about up to 3 named securities, separating documented facts from interpretation.
              - generic [ref=e92]:
                - radio "Monitor Review existing alerts of a disposable fixture workspace (read-only). Designing or sending alerts is not done here." [ref=e93]
                - generic [ref=e94]:
                  - generic [ref=e95]: Monitor
                  - generic [ref=e96]: Review existing alerts of a disposable fixture workspace (read-only). Designing or sending alerts is not done here.
            - paragraph [ref=e97]
          - generic [ref=e98]:
            - generic [ref=e99]: Selected securities (optional)
            - paragraph [ref=e100]: Optional. Separate references with commas or spaces; unresolved references stay unresolved and are shown in the plan, never guessed.
            - textbox "Selected securities (optional)" [ref=e101]
            - group "Fixture universe suggestions" [ref=e102]:
              - button "CCC , Synthetic NSE:CCC" [ref=e103] [cursor=pointer]:
                - text: CCC
                - generic [ref=e104]: ", Synthetic NSE:CCC"
              - button "AAA , Synthetic NSE:AAA" [ref=e105] [cursor=pointer]:
                - text: AAA
                - generic [ref=e106]: ", Synthetic NSE:AAA"
              - button "BBB , Synthetic NSE:BBB" [ref=e107] [cursor=pointer]:
                - text: BBB
                - generic [ref=e108]: ", Synthetic NSE:BBB"
            - paragraph [ref=e109]
          - group "Analyst context (optional)" [ref=e110]:
            - generic [ref=e112]:
              - generic [ref=e113]:
                - generic [ref=e114]: Horizon
                - combobox "Horizon" [ref=e115]:
                  - option "Not specified" [selected]
                  - option "Short"
                  - option "Medium"
                  - option "Long"
                - paragraph [ref=e116]
              - generic [ref=e117]:
                - generic [ref=e118]: Risk emphasis
                - combobox "Risk emphasis" [ref=e119]:
                  - option "Not specified" [selected]
                  - option "Low"
                  - option "Balanced"
                  - option "High"
                - paragraph [ref=e120]
            - generic [ref=e121]:
              - generic [ref=e122]: Sectors to include (Discover only)
              - paragraph [ref=e123]: Use exact sector labels from the published fixture generation, separated with semicolons. Unsupported labels are refused.
              - textbox "Sectors to include (Discover only)" [ref=e124]
              - group "Sector suggestions" [ref=e125]:
                - button "Synthetic raw sector" [ref=e126] [cursor=pointer]
              - paragraph [ref=e127]
            - generic [ref=e128]:
              - generic [ref=e129]: Excluded industries (Discover only)
              - paragraph [ref=e130]: "Only the published sector taxonomy is available: use exact sector labels, separated with semicolons. A finer industry taxonomy is unavailable; unsupported labels are refused."
              - textbox "Excluded industries (Discover only)" [ref=e131]
              - paragraph [ref=e132]
            - group "Source priorities" [ref=e133]:
              - generic [ref=e135]:
                - generic [ref=e136]:
                  - checkbox "Corporate filing" [ref=e137]
                  - text: Corporate filing
                - generic [ref=e138]:
                  - checkbox "Official macro" [ref=e139]
                  - text: Official macro
                - generic [ref=e140]:
                  - checkbox "Licensed news" [ref=e141]
                  - text: Licensed news
                - generic [ref=e142]:
                  - checkbox "Exchange disclosure" [ref=e143]
                  - text: Exchange disclosure
            - generic [ref=e144]:
              - generic [ref=e145]:
                - generic [ref=e146]: As-of instant
                - paragraph [ref=e147]: UTC-aware, e.g. 2026-10-30T10:00:00Z. Empty means the latest published generation. The server decides what is future.
                - textbox "As-of instant" [invalid] [ref=e148]:
                  - /placeholder: 2026-10-30T10:00:00Z
                  - text: 2026-10-30T10:00:00
                - paragraph [ref=e149]: As-of instant must be an ISO instant WITH an explicit offset, for example 2026-10-30T10:00:00Z or 2026-10-30T15:30:00+05:30 (no offset, date-only and numeric timestamps are rejected).
              - generic [ref=e150]:
                - generic [ref=e151]: Narrower evidence cutoff
                - paragraph [ref=e152]: UTC-aware and not later than the as-of instant. Evidence known after it is excluded.
                - textbox "Narrower evidence cutoff" [ref=e153]:
                  - /placeholder: 2026-10-29T10:00:00+00:00
                  - text: 2026-10-31T10:00:00Z
                - paragraph [ref=e154]
            - generic [ref=e155]:
              - generic [ref=e156]: Free notes
              - paragraph [ref=e157]: "Optional. 0 of 1000 characters. Notes are checked for secrets and personal data, then discarded by the server: never stored, echoed, logged or used in the answer."
              - textbox "Free notes" [ref=e158]
              - paragraph [ref=e159]
          - group "Your choices for this request" [ref=e160]:
            - generic [ref=e162]:
              - checkbox "Let the local mock model choose and label evidence A deterministic offline model that runs on this server. It selects among retrieved items and server templates; it writes no free text. Nothing leaves this machine and no external provider exists." [ref=e163]
              - generic [ref=e164]:
                - text: Let the local mock model choose and label evidence
                - generic [ref=e165]: A deterministic offline model that runs on this server. It selects among retrieved items and server templates; it writes no free text. Nothing leaves this machine and no external provider exists.
            - paragraph [ref=e166]
            - generic [ref=e167]:
              - checkbox "Allow reading the fixture workspace's alerts (read-only) Monitor mode only. Reads the single disposable fixture workspace bound on the server; this is not your account and nothing is changed, acknowledged or sent." [disabled] [ref=e168]
              - generic [ref=e169]:
                - text: Allow reading the fixture workspace's alerts (read-only)
                - generic [ref=e170]: Monitor mode only. Reads the single disposable fixture workspace bound on the server; this is not your account and nothing is changed, acknowledged or sent.
            - paragraph [ref=e171]
            - generic [ref=e172]:
              - checkbox "Keep the compiled plan on the server until it expires Needed to re-check citations after the answer. Uncheck to have the server delete the plan right after the first answer. You can also delete it yourself at any time. Neither stores your question or notes in readable form." [checked] [ref=e173]
              - generic [ref=e174]:
                - text: Keep the compiled plan on the server until it expires
                - generic [ref=e175]: Needed to re-check citations after the answer. Uncheck to have the server delete the plan right after the first answer. You can also delete it yourself at any time. Neither stores your question or notes in readable form.
          - generic [ref=e176]:
            - button "Build plan" [active] [ref=e177] [cursor=pointer]
            - button "Clear form" [ref=e178] [cursor=pointer]
            - paragraph [ref=e179]: Building a plan runs nothing and sends nothing but this form to this app's own server. You review the plan before it is executed.
        - button "Reload assistant status" [ref=e181] [cursor=pointer]
      - region [ref=e182]:
        - heading "Usage and limits" [level=2] [ref=e183]
        - paragraph [ref=e184]: "Spend is in SYNTHETIC micro-units: it is a budget mechanism for the mock model, not money."
        - button "Refresh usage" [ref=e186] [cursor=pointer]
        - paragraph [ref=e187]: No usage loaded yet.
      - region [ref=e188]:
        - heading "What this assistant can and cannot do" [level=2] [ref=e189]
        - paragraph [ref=e190]: Read from the server's capability report, not assumed.
        - list [ref=e191]:
          - listitem [ref=e192]:
            - text: It turns your question into an inspectable
            - strong [ref=e193]: plan
            - text: of typed, read-only operations. You review the plan, then run it. Nothing runs before you choose to.
          - listitem [ref=e194]: It cannot change a score, a watchlist or an alert, send a notification, place a trade, run SQL, fetch a URL or read a file. The plan has no field for any of those.
          - listitem [ref=e195]: Every sentence is rendered by the server from an item it actually retrieved and rights-checked. A model, when enabled, can only pick retrieved items and fixed server templates.
          - listitem [ref=e196]: Documented facts, unverified reports and interpretation are labelled separately. Supporting and contradicting evidence are both shown, with coverage and what was missing.
          - listitem [ref=e197]: All data is a synthetic fixture. Nothing here is a real market statement, a prediction, a causal claim or a ranking by model.
          - listitem [ref=e198]: Monitor mode reads existing alerts; it does not design or send alerts. The optional tools (relationships, alerts, stored research, event studies) work only when their own phase is accepted and enabled.
        - heading "Tools" [level=3] [ref=e199]
        - list "Tool availability" [ref=e200]:
          - listitem [ref=e201]:
            - paragraph [ref=e202]:
              - text: Screen the pinned generation
              - generic [ref=e203]: Available
            - paragraph [ref=e204]:
              - code [ref=e205]: search_screen_ast
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e206]: "Per request: up to 2 call(s), 10 result(s), 5000 ms."
          - listitem [ref=e207]:
            - paragraph [ref=e208]:
              - text: Stock evidence
              - generic [ref=e209]: Available
            - paragraph [ref=e210]:
              - code [ref=e211]: get_stock_evidence
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e212]: "Per request: up to 2 call(s), 5 result(s), 5000 ms."
          - listitem [ref=e213]:
            - paragraph [ref=e214]:
              - text: Issuer financials
              - generic [ref=e215]: Available
            - paragraph [ref=e216]:
              - code [ref=e217]: get_issuer_financials
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e218]: "Per request: up to 6 call(s), 25 result(s), 5000 ms."
          - listitem [ref=e219]:
            - paragraph [ref=e220]:
              - text: Event evidence
              - generic [ref=e221]: Available
            - paragraph [ref=e222]:
              - code [ref=e223]: get_event_evidence
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e224]: "Per request: up to 6 call(s), 25 result(s), 5000 ms."
          - listitem [ref=e225]:
            - paragraph [ref=e226]:
              - text: Public sources
              - generic [ref=e227]: Available
            - paragraph [ref=e228]:
              - code [ref=e229]: get_public_sources
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e230]: "Per request: up to 6 call(s), 10 result(s), 5000 ms."
          - listitem [ref=e231]:
            - paragraph [ref=e232]:
              - text: Coverage
              - generic [ref=e233]: Available
            - paragraph [ref=e234]:
              - code [ref=e235]: get_coverage
              - text: · read-only · core · scope global synthetic fixture
            - paragraph [ref=e236]: "Per request: up to 2 call(s), 20 result(s), 5000 ms."
          - listitem [ref=e237]:
            - paragraph [ref=e238]:
              - text: Relationships (optional P13)
              - generic [ref=e239]: Available
            - paragraph [ref=e240]:
              - code [ref=e241]: get_relationships
              - text: · read-only · optional (P13) · scope global synthetic fixture
            - paragraph [ref=e242]: "Per request: up to 4 call(s), 50 result(s), 5000 ms."
          - listitem [ref=e243]:
            - paragraph [ref=e244]:
              - text: Workspace alerts (optional P14)
              - generic [ref=e245]: Available
            - paragraph [ref=e246]:
              - code [ref=e247]: get_watchlist_alerts
              - text: · read-only · optional (P14) · scope server bound fixture workspace
            - paragraph [ref=e248]: "Per request: up to 2 call(s), 50 result(s), 5000 ms."
          - listitem [ref=e249]:
            - paragraph [ref=e250]:
              - text: Stored research result (optional P16)
              - generic [ref=e251]: Unavailable
            - paragraph [ref=e252]:
              - code [ref=e253]: run_existing_research
              - text: · read-only · optional (P16) · scope global synthetic fixture
            - paragraph [ref=e254]: Unavailable because the optional capability is not enabled. Plans mark any step that needs it as unavailable instead of failing.
            - paragraph [ref=e255]: "Per request: up to 2 call(s), 1 result(s), 30000 ms."
          - listitem [ref=e256]:
            - paragraph [ref=e257]:
              - text: Event-study result (optional P17)
              - generic [ref=e258]: Unavailable
            - paragraph [ref=e259]:
              - code [ref=e260]: read_event_studies
              - text: · read-only · optional (P17) · scope global synthetic fixture
            - paragraph [ref=e261]: Unavailable because the optional capability is not enabled. Plans mark any step that needs it as unavailable instead of failing.
            - paragraph [ref=e262]: "Per request: up to 2 call(s), 1 result(s), 45000 ms."
        - heading "Model and provider" [level=3] [ref=e263]
        - generic [ref=e264]:
          - generic [ref=e265]:
            - term [ref=e266]: Mode
            - definition [ref=e267]: Local mock model
          - generic [ref=e268]:
            - term [ref=e269]: Provider id
            - definition [ref=e270]:
              - code [ref=e271]: mock_deterministic
          - generic [ref=e272]:
            - term [ref=e273]: Locality
            - definition [ref=e274]: Local deterministic
          - generic [ref=e275]:
            - term [ref=e276]: Model version
            - definition [ref=e277]: mock-deterministic-1
          - generic [ref=e278]:
            - term [ref=e279]: External adapters
            - definition [ref=e280]: "anthropic: Disabled unconfigured; azure_openai: Disabled unconfigured; generic_http: Disabled unconfigured; google: Disabled unconfigured; openai: Disabled unconfigured"
          - generic [ref=e281]:
            - term [ref=e282]: Requested external provider ignored
            - definition [ref=e283]: Not applicable
        - paragraph [ref=e284]:
          - text: External model providers are
          - strong [ref=e285]: closed
          - text: "and cannot be turned on from this page, by a browser setting or by an environment key. A future activation would need: signed owner deployment approval (verified signature, not a flag); per-source THIRD_PARTY_AI processing rights recorded in the P01 rights registry; credentials reference resolved from a secret manager (never an environment key); privacy assessment and permitted jurisdiction; approved spend budget with a visible off-switch; provider API contract and privacy review."
        - paragraph [ref=e286]:
          - text: This is a single-user, disposable fixture binding. It is
          - strong [ref=e287]: not
          - text: production authentication, and no identifier on this page proves who you are.
        - group [ref=e288]:
          - generic "Versions and limits" [ref=e289] [cursor=pointer]
      - region [ref=e290]:
        - heading "Privacy and retention" [level=2] [ref=e291]
        - list [ref=e292]:
          - listitem [ref=e293]: Your question and options go only to this app's own server over the page's own origin. No third party receives them; no external model exists.
          - listitem [ref=e294]: "This page stores nothing in your browser: no local storage, session storage or cookies, and no history survives a reload."
          - listitem [ref=e295]: Free notes are checked for secrets and personal data, then discarded. They are never stored, echoed, logged or placed in an answer.
          - listitem [ref=e296]: You decide whether the compiled plan is kept on the server until it expires, and you can delete it at any time. Spend and rate counters are not reset by a deletion.
        - group [ref=e297]:
          - generic "Server privacy statement" [ref=e298] [cursor=pointer]
        - list [ref=e299]:
          - listitem [ref=e300]: "Synthetic fixtures only: no licensed real source is connected and no external model provider is active."
          - listitem [ref=e301]: Descriptive evidence retrieval. Not investment advice, not a recommendation, forecast or probability.
          - listitem [ref=e302]: Quantitative measurements and fixture research results make no predictive, causal, statistical-significance or superiority claim.
          - listitem [ref=e303]: Every sentence above was rendered by the server from an actually retrieved, rights-checked item; source text is quoted as untrusted data.
          - listitem [ref=e304]: "Single-user disposable fixture binding: this is NOT production authentication."
          - listitem [ref=e305]: Serialized API responses are limited to 262144 bytes; token limits use the local synthetic UTF-8 size estimate, not a live provider tokenizer.
          - listitem [ref=e306]: One planned retrieval and a fresh authorization pass share the same total tool-call and deadline budget.
      - navigation "Deterministic workstation" [ref=e307]:
        - paragraph [ref=e308]: "Prefer no AI? The deterministic workstation needs no assistant:"
        - list [ref=e309]:
          - listitem [ref=e310]:
            - link "Market leaderboard" [ref=e311] [cursor=pointer]:
              - /url: /
          - listitem [ref=e312]:
            - link "Advanced screen" [ref=e313] [cursor=pointer]:
              - /url: /#advanced-screener
          - listitem [ref=e314]:
            - link "Sectors" [ref=e315] [cursor=pointer]:
              - /url: /sectors
          - listitem [ref=e316]:
            - link "Compare" [ref=e317] [cursor=pointer]:
              - /url: /compare
          - listitem [ref=e318]:
            - link "Methodology" [ref=e319] [cursor=pointer]:
              - /url: /docs
  - contentinfo [ref=e320]:
    - generic [ref=e321]:
      - generic [ref=e322]:
        - generic [ref=e323]:
          - paragraph [ref=e324]: TrendRadar
          - paragraph [ref=e325]: A rule-based momentum screener for a legacy configured universe. Current membership and source rights have not been verified.
        - generic [ref=e326]:
          - paragraph [ref=e327]: Educational Tool — Not Investment Advice
          - paragraph [ref=e328]: All signals are rule-based and historical. Past performance does not predict future results. This tool does not recommend buying or selling securities.
        - generic [ref=e329]:
          - paragraph [ref=e330]: Regulatory note
          - paragraph [ref=e331]: "India users: sharing stock recommendations publicly may require SEBI Research Analyst (RA) or Investment Adviser (IA) registration under SEBI (Research Analysts) Regulations, 2014."
      - generic [ref=e332]:
        - generic [ref=e333]: Indian equity research · Verify source and membership dates
        - generic [ref=e334]: New scans require operator authorization and data-use approval
  - button "Open Next.js Dev Tools" [ref=e340] [cursor=pointer]
  - alert [ref=e344]
```

# Test source

```ts
  1   | import { expect, test, type Page } from "@playwright/test";
  2   | import { clone, fixtures, installBackend, normalize, type Any, type Opts } from "./mock";
  3   | test.setTimeout(120000);
  4   | let fx: Any;
  5   | test.beforeAll(() => { fx = fixtures(); });
  6   | 
  7   | async function open(page: Page, o: Opts = {}) {
  8   |   const b = installBackend(page, fx, o); await b.ready;
  9   |   await page.goto("/ask");
  10  |   await expect(page.getByTestId("status-banner")).toBeVisible({ timeout: 60000 });
  11  |   return b;
  12  | }
  13  | const question = (page: Page) => page.getByLabel("Primary research question");
  14  | const build = (page: Page) => page.getByRole("button", { name: /^Build(ing)? plan/ });
  15  | const run = (page: Page) => page.getByTestId("run-plan");
  16  | const mode = (page: Page, name: string) => page.getByRole("radio", { name: new RegExp(`^${name}`) });
  17  | const ready = async (page: Page) => { await expect(page.getByTestId("ai-status")).not.toContainText("checking", { timeout: 60000 }); await expect(question(page)).toBeVisible(); };
  18  | const focusedId = (page: Page) => page.evaluate(() => document.activeElement?.id ?? "");
  19  | async function discover(page: Page) { await question(page).fill(fx.discover_request.question); await page.getByLabel(/Let the local mock model/).check(); }
  20  | async function investigate(page: Page, q = fx.investigate_request.question) { await mode(page, "Investigate").check(); await question(page).fill(q); await page.getByLabel(/Selected securities/).fill("AAA"); await page.getByLabel(/Let the local mock model/).check(); }
  21  | const noClaims = async (page: Page) => { await expect(page.locator("[data-claim-type]")).toHaveCount(0); await expect(page.getByTestId("answer-state")).toHaveCount(0); };
  22  | 
  23  | test("validation: named visible errors with focus, raw drafts preserved, and nothing is sent", async ({ page }) => {
  24  |   const b = await open(page); await ready(page);
  25  |   await build(page).click();
  26  |   await expect(page.getByTestId("problem-summary")).toContainText("1 problem needs fixing");
  27  |   await expect(page.getByTestId("err-question")).toHaveText("Research question is required: write at least 3 characters.");
  28  |   expect(await focusedId(page)).toBe("ask-question"); await expect(question(page)).toHaveAttribute("aria-invalid", "true");
  29  |   await question(page).fill("Which names screen well?"); await expect(page.getByTestId("problem-summary")).toHaveCount(0);       // fixing a field clears its error immediately
  30  |   const asOf = page.getByLabel(/^As-of instant/), cutoff = page.getByLabel(/^Narrower evidence cutoff/);
  31  |   await asOf.fill("2026-10-30T10:00:00"); await cutoff.fill("2026-10-31T10:00:00Z");
  32  |   await build(page).click();
  33  |   await expect(page.getByTestId("problem-summary")).toContainText("1 problem needs fixing");                       // the cutoff is compared only once both instants are valid
  34  |   await expect(page.getByTestId("err-as-of")).toContainText("explicit offset"); await expect(page.getByTestId("err-as-of")).toContainText("As-of instant");
> 35  |   expect(await focusedId(page)).toBe("ask-as-of");
      |                                 ^ Error: expect(received).toBe(expected) // Object.is equality
  36  |   await expect(asOf).toHaveValue("2026-10-30T10:00:00"); await expect(cutoff).toHaveValue("2026-10-31T10:00:00Z");           // the raw draft is kept, never coerced
  37  |   await asOf.fill("2026-10-30T10:00:00Z"); await expect(page.getByTestId("err-cutoff")).toContainText("cannot be later than the as-of instant");
  38  |   await cutoff.fill("2026-10-29T10:00:00+00:00"); await expect(page.getByTestId("problem-summary")).toHaveCount(0);
  39  |   await mode(page, "Explain").check(); await page.getByLabel(/Selected securities/).fill("A B C D"); await page.getByLabel(/Sectors to include/).fill("Technology");
  40  |   await build(page).click();
  41  |   await expect(page.getByTestId("problem-summary")).toContainText("2 problems");
  42  |   await expect(page.getByTestId("err-securities")).toContainText("at most 3"); await expect(page.getByTestId("err-sectors")).toContainText("Discover");
  43  |   await page.getByTestId("problem-summary").getByRole("link").first().click(); expect(await focusedId(page)).toBe("ask-securities");
  44  |   expect(b.count("POST", "/plan")).toBe(0);
  45  | });
  46  | 
  47  | test("typed server errors are named, tied to the right field, and announced; secrets and personal data are cleared from the page", async ({ page }) => {
  48  |   const b = await open(page, { planFail: ["error_secret", "error_personal", "error_combination", "error_as_of_future"] }); await ready(page);
  49  |   await discover(page); await page.getByLabel(/Free notes/).fill("a private note");
  50  |   await build(page).click();
  51  |   await expect(page.getByTestId("err-question")).toContainText("looks like a secret"); await expect(page.getByTestId("err-question")).toContainText("did not store or echo it");
  52  |   await expect(question(page)).toHaveValue(""); await expect(page.getByLabel(/Free notes/)).toHaveValue(""); expect(await focusedId(page)).toBe("ask-question");
  53  |   await question(page).fill("Mail me at someone about AAA"); await build(page).click();
  54  |   await expect(page.getByTestId("err-question")).toContainText("personal data"); await expect(question(page)).toHaveValue("");
  55  |   await question(page).fill("Which names screen well?"); await build(page).click();
  56  |   await expect(page.getByTestId("err-mode")).toContainText("That combination of mode and context is not allowed"); expect(await focusedId(page)).toBe("ask-mode");
  57  |   await build(page).click();
  58  |   await expect(page.getByTestId("err-as-of")).toContainText("future according to the server clock"); expect(await focusedId(page)).toBe("ask-as-of");
  59  |   expect(b.count("POST", "/plan")).toBe(4);
  60  |   await expect(page.getByTestId("plan-readonly")).toHaveCount(0); await noClaims(page);
  61  | });
  62  | 
  63  | test("request-level failures (rate limit, server error, outage, invalid combination of state) say what happened and that nothing ran", async ({ page }) => {
  64  |   await open(page, { planFail: ["error_rate_limited", { status: 500, body: { detail: "boom" } }, { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } }] }); await ready(page);
  65  |   await discover(page);
  66  |   await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("Too many requests"); await expect(page.getByTestId("plan-error")).toContainText("Nothing was run");
  67  |   await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("server failed to handle the request");
  68  |   await build(page).click(); await expect(page.locator("#ask-errors")).toContainText("session store is unavailable");
  69  |   await expect(page.locator("#ask-errors")).toHaveAttribute("role", "alert");
  70  |   await expect(build(page)).toBeEnabled();                                                                    // a failed request never leaves the control locked
  71  |   await build(page).click(); await expect(page.getByTestId("plan-readonly")).toBeVisible();                   // and the next attempt works
  72  |   await expect(page.locator("#ask-errors")).toHaveText("");
  73  | });
  74  | 
  75  | test("run-time failures: rate limited, expired, tampered, already answered and not found each stop cleanly and offer a new plan", async ({ page }) => {
  76  |   const cases: [Any, RegExp][] = [["error_rate_limited", /Too many requests/], [{ status: 410, body: { detail: { schema_version: "P19_V1", code: "SESSION_EXPIRED" } } }, /plan expired/], [{ status: 409, body: { detail: { schema_version: "P19_V1", code: "STORE_TAMPERED" } } }, /refused a session-store integrity check/],
  77  |     ["error_already_answered", /already been answered/], ["error_session_not_found", /no longer exists/]];
  78  |   for (const [failure, text] of cases) {
  79  |     await open(page, { scenario: () => "discover", answerFail: [failure] }); await ready(page);
  80  |     await discover(page); await build(page).click(); await run(page).click();
  81  |     if (typeof failure === "object" && failure.body?.detail?.code === "STORE_TAMPERED") {
  82  |       await expect(page.getByTestId("unreachable-note")).toContainText(text);
  83  |       await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
  84  |       await expect(run(page)).toHaveCount(0);
  85  |     } else {
  86  |       await expect(page.locator("#ask-errors")).toContainText(text);
  87  |       await expect(page.getByTestId("answer-error")).toContainText("Nothing from it is shown");
  88  |     }
  89  |     await noClaims(page);
  90  |     await page.unrouteAll({ behavior: "ignoreErrors" });
  91  |   }
  92  | });
  93  | 
  94  | test("an invalid structured response is discarded: nothing from it is rendered, and the failure is explained", async ({ page }) => {
  95  |   const evil = "<img src=x onerror=window.__pwned=1> SURE BUY";
  96  |   await open(page, { mutateAnswer: a => { a.state = "HACKED"; a.answer.claims[0].text = evil; return a; } }); await ready(page);
  97  |   await investigate(page); await build(page).click(); await run(page).click();
  98  |   await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await noClaims(page);
  99  |   expect(await page.evaluate(() => document.body.innerText)).not.toContain("SURE BUY"); expect(await page.evaluate(() => (window as Any).__pwned)).toBeUndefined();
  100 |   await page.unrouteAll({ behavior: "ignoreErrors" });
  101 |   await open(page, { mutatePlan: p => { p.plan.steps[0].args.sql = "DROP TABLE alerts"; return p; } }); await ready(page);
  102 |   await investigate(page); await build(page).click();
  103 |   await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await expect(page.getByTestId("run-plan")).toHaveCount(0);
  104 |   await page.unrouteAll({ behavior: "ignoreErrors" });
  105 |   await open(page, { mutateAnswer: a => { a.plan_id = "pln_" + "9".repeat(32); return a; } }); await ready(page);
  106 |   await investigate(page); await build(page).click(); await run(page).click();
  107 |   await expect(page.locator("#ask-errors")).toContainText("did not match the published contract"); await noClaims(page);
  108 | });
  109 | 
  110 | test("a malformed capabilities answer or an outage shows no controls; Retry recovers", async ({ page }) => {
  111 |   const b = installBackend(page, fx, { mutateCaps: c => ({ ...c, surprise: 1 }) }); await b.ready;
  112 |   await page.goto("/ask");
  113 |   await expect(page.getByTestId("unreachable-note")).toContainText("did not match the published contract");
  114 |   await expect(question(page)).toHaveCount(0); await expect(page.getByTestId("ai-status")).toHaveText("Assistant: status unknown");
  115 |   await expect(page.getByTestId("fallback-links")).toBeVisible();
  116 |   await page.unrouteAll({ behavior: "ignoreErrors" });
  117 |   const c = installBackend(page, fx, { capsFail: { status: 503, body: { detail: { schema_version: "P19_V1", code: "STORE_UNAVAILABLE" } } } }); await c.ready;
  118 |   await page.reload(); await expect(page.getByTestId("unreachable-note")).toContainText("session store is unavailable");
  119 |   c.setCaps("capabilities"); await page.getByRole("button", { name: "Retry" }).click();
  120 |   await ready(page); await expect(question(page)).toBeVisible();
  121 | });
  122 | 
  123 | test("403 on load: the assistant is shown as OFF, no controls and no data are rendered, only the deterministic workstation", async ({ page }) => {
  124 |   const b = await open(page, { capsFail: "error_disabled" });
  125 |   await expect(page.getByTestId("denied-note")).toContainText("switched off on this server"); await expect(page.getByTestId("ai-status")).toHaveText("Assistant: OFF");
  126 |   await expect(question(page)).toHaveCount(0); await expect(build(page)).toHaveCount(0); await expect(page.getByTestId("fallback-links")).toBeVisible();
  127 |   expect(b.count("POST", "/plan")).toBe(0);
  128 |   await expect(page.getByRole("button", { name: "Check again" })).toBeEnabled();
  129 | });
  130 | 
  131 | test("a changed workspace or capability scope removes old research and requires fresh context and consent", async ({ page }) => {
  132 |   for (const failure of ["error_workspace_rebound", "error_capability_scope"]) {
  133 |     await open(page, { answerFail: [failure] }); await ready(page);
  134 |     await mode(page, "Monitor").check();
  135 |     await question(page).fill(fx.monitor_scope_request.question);
```