# Cost model (`backend/app/forecast/costs.py`)

Line items, not an all-in figure; each applied to the correct side and to the actual executed value.

| Line item | Value used | Source |
|---|---|---|
| Brokerage (delivery) | 0 | Zerodha charges page, 18 Nov 2026 (illustrative broker, not the owner's) |
| STT | 0.1% buy **and** sell | same page; NSE page named by the mandate timed out (not re-verified) |
| Stamp duty | 0.015% **buy side only** | same |
| NSE transaction charge | 0.00307% each side | same |
| SEBI turnover fee | Rs10/crore = 0.0001% each side | same |
| GST | 18% on brokerage + SEBI + transaction charges | same |
| DP charge | Rs15.34 per scrip **sold**, any quantity (includes its own GST) | same |
| Slippage per side | OPTIMISTIC 0.05% / BASE 0.10% / CONSERVATIVE 0.25% | **assumption** (daily bars carry no bid/ask) |

Round trip (buy then sell of the same value): statutory only ≈ 0.224% at Rs10 lakh, 0.253% at Rs50,000 (the flat DP charge dominates small positions). With slippage: BASE 0.424% (Rs10 lakh), 0.453% (Rs50,000); OPTIMISTIC 0.32–0.35%; CONSERVATIVE 0.72–0.75%. The earlier research ledger's flat 0.438% round trip happens to sit inside this range but was an uncited estimate; it is superseded by this module.

Safeguards: the scenario refuses a trade date outside its asserted window (2025-10-16 onward; rates inside the window were **assumed equal to today's and not verified**, and exchange/DP charges have changed historically); zero value costs nothing (no flat DP on a zero sale); NaN/negative values and unknown sides raise. Only executed deltas are charged: a re-selected name is not bought or sold again (test `test_retained_names_are_not_charged_again`). Personal capital-gains tax is not modelled (no tax advice). Halts, price bands and delistings are not modelled (daily bars only); an unavailable open leaves a buy unfilled and a sell postponed.
