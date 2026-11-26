# Integration and verification, cycle 1 · 25 Nov 2026

**Product:** unchanged. No candidate met its development gate, so nothing was promoted and no ranking or forecast display changed.
- The frozen v1 ranking, the research panels and the two prospective studies are untouched.
- Hashes unchanged: plist `c1ba374d`, DIST contract `52674dd5`, RANGE_IV registration `dbd0e44a`.

**Verification of this cycle's research code:**

| Check | Result |
|---|---|
| Independent review (tr-quant-auditor, read-only) | No leakage. Findings addressed in amendment 1 |
| Row alignment of every expert file | Asserted |
| Frozen matured median | Reproduced (asserted equal to the C1 issued table on all 95,927 rows) |
| Planted-signal injection test | Machinery recovers +0.088 pp from an IC 0.20 signal |
| Futility bounds | Computed with `app.forecast.inference.futility` |

**Not run:** the full backend and frontend regression suites. No product code changed; the last full results (24–25 Nov) remain the reference and are dated evidence, not new runs.

**Startup and refresh:** unchanged. The Friday DIST_RISK_v1 job is installed (next 27 Nov 18:30 IST). RANGE_IV_v1 is manual.
