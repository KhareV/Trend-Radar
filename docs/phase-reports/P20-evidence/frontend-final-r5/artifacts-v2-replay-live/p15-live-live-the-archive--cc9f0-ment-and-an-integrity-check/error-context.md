# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: p15-live.spec.ts >> live: the archive, an as-known replay with ranks, a realized outcome, a saved generation, an unreproducible moment and an integrity check
- Location: tests/v2-replay-live/p15-live.spec.ts:5:5

# Error details

```
Test timeout of 90000ms exceeded.
```

```
Error: page.evaluate: Test timeout of 90000ms exceeded.
 Please check out https://github.com/dequelabs/axe-core-npm/blob/develop/packages/playwright/error-handling.md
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
      - link "Replay" [ref=e42] [cursor=pointer]:
        - /url: /replay
      - link "Methodology" [ref=e43] [cursor=pointer]:
        - /url: /docs
      - generic "Research history requires approved point-in-time data" [ref=e44]: Research · unavailable
      - button "Compact tables" [ref=e45] [cursor=pointer]
  - main [ref=e46]:
    - generic [ref=e47]:
      - generic [ref=e48]:
        - heading "Historical replay" [level=1] [ref=e49]
        - paragraph [ref=e50]: "Reconstruct what could have been known at a past moment, from an immutable archive. It is read-only and descriptive: it is not a backtest, a forecast or a recommendation, and it uses membership and symbols as known at the cutoff, not today’s."
      - region [ref=e51]:
        - heading "What the archive holds" [level=2] [ref=e52]
        - paragraph [ref=e53]:
          - text: State
          - strong [ref=e54]: ACTIVE
          - text: · mode
          - strong [ref=e55]: fixture synthetic only
          - text: · empirical use
          - strong [ref=e56]: blocked (no licensed historical source)
          - text: . Sessions 2024-01-01 to 2025-08-08 (420), calendar synthetic weekday only.
        - region "Archive datasets" [ref=e57]:
          - table [ref=e58]:
            - caption [ref=e59]: 10 immutable datasets. Hashes are over the canonical uncompressed content.
            - rowgroup [ref=e60]:
              - row [ref=e61]:
                - columnheader "Kind" [ref=e62]
                - columnheader "Vintage" [ref=e63]
                - columnheader "Rights" [ref=e64]
                - columnheader "Records" [ref=e65]
                - columnheader "Integrity" [ref=e66]
            - rowgroup [ref=e67]:
              - row [ref=e68]:
                - rowheader "sessions" [ref=e69]
                - cell "calendar-SYNTHETIC_WEEKDAY_ONLY" [ref=e70]
                - cell "synthetic only" [ref=e71]
                - cell "420" [ref=e72]
                - cell [ref=e73]:
                  - button "Verify sessions calendar-SYNTHETIC_WEEKDAY_ONLY" [ref=e74] [cursor=pointer]: Verify
              - row [ref=e75]:
                - rowheader "security master" [ref=e76]
                - cell "master-v1" [ref=e77]
                - cell "synthetic only" [ref=e78]
                - cell "53" [ref=e79]
                - cell [ref=e80]:
                  - button "Verify security master master-v1" [ref=e81] [cursor=pointer]: Verify
              - row [ref=e82]:
                - rowheader "benchmark bars" [ref=e83]
                - cell "bench-v1" [ref=e84]
                - cell "synthetic only" [ref=e85]
                - cell "419" [ref=e86]
                - cell [ref=e87]:
                  - button "Verify benchmark bars bench-v1" [ref=e88] [cursor=pointer]: Verify
              - row [ref=e89]:
                - rowheader "price bars" [ref=e90]
                - cell "bars-v1" [ref=e91]
                - cell "synthetic only" [ref=e92]
                - cell "3730" [ref=e93]
                - cell [ref=e94]:
                  - button "Verify price bars bars-v1" [ref=e95] [cursor=pointer]: Verify
              - row [ref=e96]:
                - rowheader "universe membership" [ref=e97]
                - cell "members-v1" [ref=e98]
                - cell "synthetic only" [ref=e99]
                - cell "14" [ref=e100]
                - cell [ref=e101]:
                  - button "Verify universe membership members-v1" [ref=e102] [cursor=pointer]: Verify
              - row [ref=e103]:
                - rowheader "saved observations" [ref=e104]
                - cell "gen-eab60e75" [ref=e105]
                - cell "synthetic only" [ref=e106]
                - cell "7" [ref=e107]
                - cell [ref=e108]:
                  - button "Verify saved observations gen-eab60e75" [ref=e109] [cursor=pointer]: Verify
              - row [ref=e110]:
                - rowheader "corporate actions" [ref=e111]
                - cell "actions-v1" [ref=e112]
                - cell "synthetic only" [ref=e113]
                - cell "1" [ref=e114]
                - cell [ref=e115]:
                  - button "Verify corporate actions actions-v1" [ref=e116] [cursor=pointer]: Verify
              - row [ref=e117]:
                - rowheader "saved observations" [ref=e118]
                - cell "gen-307ec01b" [ref=e119]
                - cell "synthetic only" [ref=e120]
                - cell "7" [ref=e121]
                - cell [ref=e122]:
                  - button "Verify saved observations gen-307ec01b" [ref=e123] [cursor=pointer]: Verify
              - row [ref=e124]:
                - rowheader "financial vintages" [ref=e125]
                - cell "fin-v1" [ref=e126]
                - cell "synthetic only" [ref=e127]
                - cell "2" [ref=e128]
                - cell [ref=e129]:
                  - button "Verify financial vintages fin-v1" [ref=e130] [cursor=pointer]: Verify
              - row [ref=e131]:
                - rowheader "price bars" [ref=e132]
                - cell "bars-reprice" [ref=e133]
                - cell "synthetic only" [ref=e134]
                - cell "1" [ref=e135]
                - cell [ref=e136]:
                  - button "Verify price bars bars-reprice" [ref=e137] [cursor=pointer]: Verify
        - status [ref=e138]
        - list [ref=e139]:
          - listitem [ref=e140]: A replay of a SYNTHETIC fixture demonstrates code and the user interface only; it is not evidence about any market.
          - listitem [ref=e141]: "No survivorship-bias-free claim is made: that needs a licensed historical constituent source proven to include inactive and delisted listings."
          - listitem [ref=e142]: Factor values are recomputed from RAW bars adjusted only for splits and bonuses known at the cutoff; dividends, rights issues and mergers are not applied to inputs.
          - listitem [ref=e143]: A realized outcome is a label measured after the decision; it is never an input and is not a forecast or a validated strategy result.
          - listitem [ref=e144]: Ranks are computed only among members that have a complete factor history; recent listings and short histories are left out of the ranks, which is itself a selection effect.
          - listitem [ref=e145]: Calendar basis and inactive-listing coverage are declared by the data supplier and recorded here; this application does not verify them.
      - region [ref=e146]:
        - heading "Choose a moment" [level=2] [ref=e147]
        - paragraph [ref=e148]: The date and time are read as India Standard Time (UTC+05:30) and sent as the exact UTC instant shown.
        - generic [ref=e149]:
          - generic [ref=e150]:
            - text: Decision date (India)
            - textbox "Decision date (India)" [ref=e151]: 2025-06-16
          - generic [ref=e152]:
            - text: Time (India Standard Time)
            - textbox "Time (India Standard Time)" [ref=e153]: 16:30
          - paragraph [ref=e154]:
            - text: "Research cutoff:"
            - status [ref=e155]: 2025-06-16T11:00:00.000Z
            - text: (UTC). Exchange sessions close 15:30 IST; data becomes available after the close.
          - generic [ref=e156]:
            - text: Universe
            - combobox "Universe" [ref=e157]:
              - option "U_FIXTURE" [selected]
          - group "What to replay" [ref=e158]:
            - generic [ref=e160]:
              - radio "Recompute factors as known (pit_core_v1)" [checked] [ref=e161]
              - text: Recompute factors as known (pit_core_v1)
            - generic [ref=e162]:
              - radio "Show the saved scan generation (legacy_v1, as stored)" [ref=e163]
              - text: Show the saved scan generation (legacy_v1, as stored)
          - generic [ref=e164]:
            - text: Realized outcome horizon, sessions (optional)
            - spinbutton "Realized outcome horizon, sessions (optional)" [ref=e165]: "5"
          - paragraph [ref=e166]: Adds a separate “realized after the decision” block. It never changes the inputs above it.
          - generic [ref=e167]:
            - checkbox "Include financial vintages known at that time (when the archive has them)" [checked] [ref=e168]
            - text: Include financial vintages known at that time (when the archive has them)
          - generic [ref=e169]:
            - checkbox "Use the archive as it stood on an earlier date (what had been stored by then)" [ref=e170]
            - text: Use the archive as it stood on an earlier date (what had been stored by then)
          - button "Replay this moment" [ref=e172] [cursor=pointer]
      - generic [ref=e173]:
        - region [ref=e174]:
          - heading "Replay result" [active] [level=2] [ref=e175]
          - paragraph [ref=e176]:
            - generic [ref=e177]: synthetic fixture only
            - generic [ref=e178]: "Empirical use: blocked"
          - paragraph [ref=e179]: Synthetic or approximate inputs. This shows how the replay works; it says nothing about any real market and cannot support an empirical claim.
          - paragraph [ref=e180]: No survivorship-bias-free, empirically validated or forecasting claim is made by this replay.
          - paragraph [ref=e181]: "Asked for: cutoff 2025-06-16T11:00:00.000000Z · archive as it stood 2026-11-06T09:31:02.029092Z · universe U_FIXTURE · recomputed factors"
        - region [ref=e182]:
          - heading "Five clocks" [level=2] [ref=e183]
          - paragraph [ref=e184]: Valid time, publication, first-known, archive and research cutoff are kept apart. Only information available by the cutoff feeds an input.
          - region "Clocks" [ref=e185]:
            - table [ref=e186]:
              - caption [ref=e187]: The instants this replay used.
              - rowgroup [ref=e188]:
                - row [ref=e189]:
                  - columnheader "Clock" [ref=e190]
                  - columnheader "Value" [ref=e191]
              - rowgroup [ref=e192]:
                - row [ref=e193]:
                  - rowheader "Research cutoff (UTC)" [ref=e194]
                  - cell "2025-06-16T11:00:00.000000Z" [ref=e195]
                - row [ref=e196]:
                  - rowheader "Decision session (exchange-local date)" [ref=e197]
                  - cell "2025-06-16" [ref=e198]
                - row [ref=e199]:
                  - rowheader "That session closed (UTC)" [ref=e200]
                  - cell "2025-06-16T10:00:00.000000Z" [ref=e201]
                - row [ref=e202]:
                  - rowheader "Archive as it stood on (UTC)" [ref=e203]
                  - cell "2026-11-06T09:31:02.029092Z" [ref=e204]
                - row [ref=e205]:
                  - rowheader "Calendar basis" [ref=e206]
                  - cell "SYNTHETIC_WEEKDAY_ONLY — holidays are not verified" [ref=e207]
        - region [ref=e208]:
          - heading "Universe at that time" [level=2] [ref=e209]
          - paragraph [ref=e210]: Members known by the cutoff and effective on the decision session — not today’s survivors and not today’s tickers.
          - region "Universe members" [ref=e211]:
            - table [ref=e212]:
              - caption [ref=e213]: 8 listings · 2 excluded · state available
              - rowgroup [ref=e214]:
                - row [ref=e215]:
                  - columnheader "Listing" [ref=e216]
                  - columnheader "Symbol then" [ref=e217]
                  - columnheader "Identity" [ref=e218]
                  - columnheader "Member since" [ref=e219]
                  - columnheader "Known at (UTC)" [ref=e220]
              - rowgroup [ref=e221]:
                - row [ref=e222]:
                  - rowheader "lst_aaa" [ref=e223]
                  - cell "AAA" [ref=e224]
                  - cell "verified" [ref=e225]
                  - cell "2024-01-01" [ref=e226]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e227]
                - row [ref=e228]:
                  - rowheader "lst_bbb" [ref=e229]
                  - cell "BBB" [ref=e230]
                  - cell "verified" [ref=e231]
                  - cell "2024-01-01" [ref=e232]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e233]
                - row [ref=e234]:
                  - rowheader "lst_ccc" [ref=e235]
                  - cell "CCC" [ref=e236]
                  - cell "verified" [ref=e237]
                  - cell "2024-01-01" [ref=e238]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e239]
                - row [ref=e240]:
                  - rowheader "lst_del" [ref=e241]
                  - cell "DEL" [ref=e242]
                  - cell "verified" [ref=e243]
                  - cell "2024-01-01" [ref=e244]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e245]
                - row [ref=e246]:
                  - rowheader "lst_ipo" [ref=e247]
                  - cell "IPO" [ref=e248]
                  - cell "verified" [ref=e249]
                  - cell "2025-06-02" [ref=e250]
                  - cell "2025-05-26T11:00:00.000000Z" [ref=e251]
                - row [ref=e252]:
                  - rowheader "lst_rep" [ref=e253]
                  - cell "REP" [ref=e254]
                  - cell "verified" [ref=e255]
                  - cell "2024-01-01" [ref=e256]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e257]
                - row [ref=e258]:
                  - rowheader "lst_reuse2" [ref=e259]
                  - cell "REUSE" [ref=e260]
                  - cell "verified" [ref=e261]
                  - cell "2024-10-07" [ref=e262]
                  - cell "2024-09-30T11:00:00.000000Z" [ref=e263]
                - row [ref=e264]:
                  - rowheader "lst_spl" [ref=e265]
                  - cell "SPL" [ref=e266]
                  - cell "verified" [ref=e267]
                  - cell "2024-01-01" [ref=e268]
                  - cell "2023-12-01T00:00:00.000000Z" [ref=e269]
          - group [ref=e270]:
            - generic "2 listings not members at that time, and why" [ref=e271] [cursor=pointer]
        - region [ref=e272]:
          - heading "Factor inputs and ranks" [level=2] [ref=e273]
          - paragraph [ref=e274]: Recomputed (pit_core_v1) from RAW bars known by the cutoff, adjusted only for splits and bonuses known by then. A factor that cannot be computed shows its state, never a neutral number.
          - region "Factor table" [ref=e275]:
            - table [ref=e276]:
              - caption [ref=e277]: "Ranked among members with a complete history (a selection effect: recent listings and short histories are left out). Cohort sizes, of 8 members: Relative strength 6 (ranked) · Momentum 12−1 6 (ranked) · Closeness to 252-session high 6 (ranked) · 63-session excess return vs benchmark 7 (ranked)"
              - rowgroup [ref=e278]:
                - row [ref=e279]:
                  - columnheader "Listing" [ref=e280]
                  - columnheader "Relative strength" [ref=e281]
                  - columnheader "Momentum 12−1" [ref=e282]
                  - columnheader "Closeness to 252-session high" [ref=e283]
                  - columnheader "63-session excess return vs benchmark" [ref=e284]
                  - columnheader "Rank by relative strength" [ref=e285]
              - rowgroup [ref=e286]:
                - row [ref=e287]:
                  - rowheader "lst_aaa AAA · 381 sessions listed" [ref=e288]:
                    - text: lst_aaa
                    - generic [ref=e289]: AAA · 381 sessions listed
                  - cell "0.1517" [ref=e290]
                  - cell "0.2597" [ref=e291]
                  - cell "100" [ref=e292]
                  - cell "0.0133" [ref=e293]
                  - cell "#4 of 6 percentile 40 of 100" [ref=e294]:
                    - text: "#4 of 6"
                    - generic [ref=e295]: percentile 40 of 100
                - row [ref=e296]:
                  - rowheader "lst_bbb BBB · 381 sessions listed" [ref=e297]:
                    - text: lst_bbb
                    - generic [ref=e298]: BBB · 381 sessions listed
                  - cell "0.2385" [ref=e299]
                  - cell "0.4137" [ref=e300]
                  - cell "100" [ref=e301]
                  - cell "0.0474" [ref=e302]
                  - cell "#2 of 6 percentile 80 of 100" [ref=e303]:
                    - text: "#2 of 6"
                    - generic [ref=e304]: percentile 80 of 100
                - row [ref=e305]:
                  - rowheader "lst_ccc CCC · 381 sessions listed" [ref=e306]:
                    - text: lst_ccc
                    - generic [ref=e307]: CCC · 381 sessions listed
                  - cell "0.0725" [ref=e308]
                  - cell "0.1224" [ref=e309]
                  - cell "100" [ref=e310]
                  - cell "-0.0197" [ref=e311]
                  - cell "#6 of 6 percentile 0 of 100" [ref=e312]:
                    - text: "#6 of 6"
                    - generic [ref=e313]: percentile 0 of 100
                - row [ref=e314]:
                  - rowheader "lst_del DEL · 381 sessions listed" [ref=e315]:
                    - text: lst_del
                    - generic [ref=e316]: DEL · 381 sessions listed
                  - cell "0.3336" [ref=e317]
                  - cell "0.5865" [ref=e318]
                  - cell "100" [ref=e319]
                  - cell "0.0825" [ref=e320]
                  - cell "#1 of 6 percentile 100 of 100" [ref=e321]:
                    - text: "#1 of 6"
                    - generic [ref=e322]: percentile 100 of 100
                - row [ref=e323]:
                  - rowheader "lst_ipo IPO · 11 sessions listed" [ref=e324]:
                    - text: lst_ipo
                    - generic [ref=e325]: IPO · 11 sessions listed
                  - cell "insufficient history 11 sessions since listing; 253 needed" [ref=e326]:
                    - generic [ref=e327]:
                      - generic [ref=e328]: insufficient history
                      - generic [ref=e329]: 11 sessions since listing; 253 needed
                  - cell "insufficient history 11 sessions since listing; 253 needed" [ref=e330]:
                    - generic [ref=e331]:
                      - generic [ref=e332]: insufficient history
                      - generic [ref=e333]: 11 sessions since listing; 253 needed
                  - cell "insufficient history 11 sessions since listing; 252 needed" [ref=e334]:
                    - generic [ref=e335]:
                      - generic [ref=e336]: insufficient history
                      - generic [ref=e337]: 11 sessions since listing; 252 needed
                  - cell "insufficient history 11 sessions since listing; 64 needed" [ref=e338]:
                    - generic [ref=e339]:
                      - generic [ref=e340]: insufficient history
                      - generic [ref=e341]: 11 sessions since listing; 64 needed
                  - cell "not ranked" [ref=e342]
                - row [ref=e343]:
                  - rowheader "lst_rep REP · 381 sessions listed" [ref=e344]:
                    - text: lst_rep
                    - generic [ref=e345]: REP · 381 sessions listed
                  - cell "0.1353" [ref=e346]
                  - cell "0.231" [ref=e347]
                  - cell "100" [ref=e348]
                  - cell "0.0066" [ref=e349]
                  - cell "#5 of 6 percentile 20 of 100" [ref=e350]:
                    - text: "#5 of 6"
                    - generic [ref=e351]: percentile 20 of 100
                - row [ref=e352]:
                  - rowheader "lst_reuse2 REUSE · 181 sessions listed" [ref=e353]:
                    - text: lst_reuse2
                    - generic [ref=e354]: REUSE · 181 sessions listed
                  - cell "insufficient history 181 sessions since listing; 253 needed" [ref=e355]:
                    - generic [ref=e356]:
                      - generic [ref=e357]: insufficient history
                      - generic [ref=e358]: 181 sessions since listing; 253 needed
                  - cell "insufficient history 181 sessions since listing; 253 needed" [ref=e359]:
                    - generic [ref=e360]:
                      - generic [ref=e361]: insufficient history
                      - generic [ref=e362]: 181 sessions since listing; 253 needed
                  - cell "insufficient history 181 sessions since listing; 252 needed" [ref=e363]:
                    - generic [ref=e364]:
                      - generic [ref=e365]: insufficient history
                      - generic [ref=e366]: 181 sessions since listing; 252 needed
                  - cell "-0.0132" [ref=e367]
                  - cell "not ranked" [ref=e368]
                - row [ref=e369]:
                  - rowheader "lst_spl SPL · 381 sessions listed" [ref=e370]:
                    - text: lst_spl
                    - generic [ref=e371]: SPL · 381 sessions listed
                  - cell "0.1684" [ref=e372]
                  - cell "0.2891" [ref=e373]
                  - cell "100" [ref=e374]
                  - cell "0.02" [ref=e375]
                  - cell "#3 of 6 percentile 60 of 100" [ref=e376]:
                    - text: "#3 of 6"
                    - generic [ref=e377]: percentile 60 of 100
          - paragraph [ref=e378]: "Benchmark BENCH:NIFTY_FIXTURE: gaps · 1 session(s) missing in the window."
        - region [ref=e379]:
          - heading "Financial vintages as known" [level=2] [ref=e380]
          - paragraph [ref=e381]: The latest revision of each period with an availability instant at or before the cutoff. A later restatement is not visible.
          - list [ref=e382]:
            - listitem [ref=e383]:
              - text: iss_aaa
              - paragraph [ref=e384]: "Revenue 2024-12-31: 100 INR_CR · revision 1 · available 2025-02-24T11:00:00.000000Z"
        - region [ref=e385]:
          - heading "Realized after the decision" [level=2] [ref=e386]
          - paragraph [ref=e387]: A label measured later with information that did not exist at the cutoff. It is never an input, not a forecast and not a strategy result.
          - paragraph [ref=e388]: "5 sessions: 2025-06-16 → 2025-06-23 · split adjusted close to close price change no dividends no costs"
          - region "Realized outcomes" [ref=e389]:
            - table [ref=e390]:
              - caption [ref=e391]: Price change over the horizon. A listing that stopped trading has no value, not a zero.
              - rowgroup [ref=e392]:
                - row [ref=e393]:
                  - columnheader "Listing" [ref=e394]
                  - columnheader "State" [ref=e395]
                  - columnheader "Price change" [ref=e396]
              - rowgroup [ref=e397]:
                - row [ref=e398]:
                  - rowheader "lst_aaa" [ref=e399]
                  - cell "realized" [ref=e400]
                  - cell "0.50%" [ref=e401]
                - row [ref=e402]:
                  - rowheader "lst_bbb" [ref=e403]
                  - cell "realized" [ref=e404]
                  - cell "0.75%" [ref=e405]
                - row [ref=e406]:
                  - rowheader "lst_ccc" [ref=e407]
                  - cell "realized" [ref=e408]
                  - cell "0.25%" [ref=e409]
                - row [ref=e410]:
                  - rowheader "lst_del" [ref=e411]
                  - cell "realized" [ref=e412]
                  - cell "1.00%" [ref=e413]
                - row [ref=e414]:
                  - rowheader "lst_ipo" [ref=e415]
                  - cell "realized" [ref=e416]
                  - cell "1.51%" [ref=e417]
                - row [ref=e418]:
                  - rowheader "lst_rep" [ref=e419]
                  - cell "realized" [ref=e420]
                  - cell "0.45%" [ref=e421]
                - row [ref=e422]:
                  - rowheader "lst_reuse2" [ref=e423]
                  - cell "realized" [ref=e424]
                  - cell "0.30%" [ref=e425]
                - row [ref=e426]:
                  - rowheader "lst_spl" [ref=e427]
                  - cell "realized" [ref=e428]
                  - cell "0.55%" [ref=e429]
        - region [ref=e430]:
          - heading "Survivorship, limits and provenance" [level=2] [ref=e431]
          - list [ref=e432]:
            - listitem [ref=e433]: no survivorship bias free claim
            - listitem [ref=e434]: synthetic universe not a real historical constituent list
          - paragraph [ref=e435]:
            - strong [ref=e436]: "1"
            - text: "member was delisted after this date (realized after decision): kept in the universe, never an input."
          - list [ref=e437]:
            - listitem [ref=e438]: A replay of a SYNTHETIC fixture demonstrates code and the user interface only; it is not evidence about any market.
            - listitem [ref=e439]: "No survivorship-bias-free claim is made: that needs a licensed historical constituent source proven to include inactive and delisted listings."
            - listitem [ref=e440]: Factor values are recomputed from RAW bars adjusted only for splits and bonuses known at the cutoff; dividends, rights issues and mergers are not applied to inputs.
            - listitem [ref=e441]: A realized outcome is a label measured after the decision; it is never an input and is not a forecast or a validated strategy result.
            - listitem [ref=e442]: Ranks are computed only among members that have a complete factor history; recent listings and short histories are left out of the ranks, which is itself a selection effect.
            - listitem [ref=e443]: Calendar basis and inactive-listing coverage are declared by the data supplier and recorded here; this application does not verify them.
          - group [ref=e444]:
            - generic "Datasets and hashes behind this replay" [ref=e445] [cursor=pointer]
      - status [ref=e446]: "Replay complete: synthetic fixture only."
  - contentinfo [ref=e447]:
    - generic [ref=e448]:
      - generic [ref=e449]:
        - generic [ref=e450]:
          - paragraph [ref=e451]: TrendRadar
          - paragraph [ref=e452]: A rule-based momentum screener for a legacy configured universe. Current membership and source rights have not been verified.
        - generic [ref=e453]:
          - paragraph [ref=e454]: Educational Tool — Not Investment Advice
          - paragraph [ref=e455]: All signals are rule-based and historical. Past performance does not predict future results. This tool does not recommend buying or selling securities.
        - generic [ref=e456]:
          - paragraph [ref=e457]: Regulatory note
          - paragraph [ref=e458]: "India users: sharing stock recommendations publicly may require SEBI Research Analyst (RA) or Investment Adviser (IA) registration under SEBI (Research Analysts) Regulations, 2014."
      - generic [ref=e459]:
        - generic [ref=e460]: Indian equity research · Verify source and membership dates
        - generic [ref=e461]: New scans require operator authorization and data-use approval
  - button "Open Next.js Dev Tools" [ref=e467] [cursor=pointer]
  - alert [ref=e471]
```

# Test source

```ts
  1  | import AxeBuilder from "@axe-core/playwright";
  2  | import { expect, test } from "@playwright/test";
  3  | 
  4  | // No page.route anywhere: the page talks to the real FastAPI process and its disposable synthetic archive (decision session 2025-06-16, calendar 2024-01-01..2025-08-08).
  5  | test("live: the archive, an as-known replay with ranks, a realized outcome, a saved generation, an unreproducible moment and an integrity check", async ({ page }) => {
  6  |   const sent: { url: string; method: string; body: string }[] = [];
  7  |   page.on("request", request => { if (request.url().includes("/api/v2/replay")) sent.push({ url: new URL(request.url()).pathname, method: request.method(), body: request.postData() ?? "" }); });
  8  |   await page.goto("/replay");
  9  |   await expect(page.getByRole("heading", { name: "Historical replay", exact: true })).toBeVisible();
  10 |   await expect(page.locator("#archive")).toContainText("immutable dataset");
  11 |   await expect(page.locator("#archive")).toContainText("Sessions 2024-01-01 to 2025-08-08 (420)");
  12 |   expect(sent.every(s => s.method === "GET")).toBe(true);                                                     // nothing about any moment has been sent
  13 | 
  14 |   // 1. recompute as known, with an outcome and financial vintages
  15 |   await page.getByLabel("Decision date (India)").fill("2025-06-16");
  16 |   await page.getByLabel(/Realized outcome horizon/).fill("5");
  17 |   await page.getByLabel(/Include financial vintages/).check();
  18 |   await page.getByRole("button", { name: "Replay this moment" }).click();
  19 |   await expect(page.getByRole("heading", { name: "Replay result" })).toBeFocused();
  20 |   await expect(page.getByTestId("validity")).toContainText("synthetic fixture only");
  21 |   const factors = page.getByRole("region", { name: "Factor table" });
  22 |   await expect(factors.locator("tr", { hasText: "lst_del" })).toContainText("#1 of 6");
  23 |   await expect(factors.locator("tr", { hasText: "lst_ipo" })).toContainText("insufficient history");
  24 |   await expect(page.locator("#universe")).not.toContainText("lst_late");
  25 |   await expect(page.locator("#universe")).toContainText("lst_reuse2");
  26 |   await expect(page.locator("#financials")).toContainText("Revenue 2024-12-31: 100");                            // the restatement (93) was not yet known
  27 |   await expect(page.locator("#outcome")).toContainText("Realized after the decision");
  28 |   await expect(page.locator("#outcome").locator("tr", { hasText: "lst_aaa" })).toContainText("0.50%");
> 29 |   expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
     |           ^ Error: page.evaluate: Test timeout of 90000ms exceeded.
  30 | 
  31 |   // 2. the saved generation, as stored
  32 |   await page.getByLabel(/Show the saved scan generation/).check();
  33 |   await page.getByRole("button", { name: "Replay this moment" }).click();
  34 |   await expect(page.locator("#saved")).toContainText("not recomputed");
  35 |   await expect(page.getByRole("region", { name: "Saved observations" })).toContainText("lst_aaa");
  36 | 
  37 |   // 3. a moment before anything was archived is unreproducible, not approximated
  38 |   await page.getByLabel(/Recompute factors as known/).check();
  39 |   await page.getByLabel(/Use the archive as it stood/).check();
  40 |   await page.getByLabel("Archive date (India)").fill("2025-12-31");
  41 |   await page.getByRole("button", { name: "Replay this moment" }).click();
  42 |   await expect(page.getByTestId("validity")).toContainText("unreproducible");
  43 |   await expect(page.getByRole("region", { name: "Factor table" })).toHaveCount(0);
  44 | 
  45 |   // 4. integrity check of a real dataset
  46 |   await page.getByRole("button", { name: /^Verify price bars bars-v1/ }).click();
  47 |   await expect(page.getByText(/every partition matches its recorded hash/)).toBeAttached();
  48 |   const writes = sent.filter(s => s.method !== "GET" && !(s.method === "POST" && s.url === "/api/v2/replay/replay"));
  49 |   expect(writes).toEqual([]);                                                                                 // the only non-GET call is the replay itself
  50 | });
  51 | 
```