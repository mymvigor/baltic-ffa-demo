# FFA Workbench — local update and deployment

## Market update repair

Global **Update market data** is restored. Collection checks internal date gaps and uses bounded historical date-range requests; a pending recovery resumes after failure. Install both updated packages and configure `github_actions_token` (Actions read/write) for frontend-triggered collection. Private Actions and historical-data entitlement are still required; online jobs have not been verified from this environment. See DATA_UPDATE_FIX.md.

## What changed

- Five areas: Forecast, Spot Market, Forward Market, Market Research and Position Management. Forecast calculation formulas and historical forecast records were not changed.
- Spot trend/MA5/MA20/Bollinger bands, daily-change bars and seasonality are visible together. Spot/Forward default to 3M, with separate remembered ranges. Miniature sliders are removed; charts retain pan, zoom and reset.
- Price Explorer searches all available vessels/benchmarks without an opt-in switch. Compare Mode controls a single chart: Absolute, Normalized, Difference, Ratio, Basis or Basis %. No extra Difference/Basis chart is rendered in other modes. Two-series Difference is A−B; for three or more, each other series is compared with Base. Only Difference has fixed horizontal Upper (95%), Median (50%) and Lower (5%) references, computed from finite paired observations in the selected interval, with sample counts. Missing quotes are never filled. Basis retains its independent within-delivery rolling context; Difference has no rolling-window/statistics selector.
- Calendar Overlay retains each historical series' complete stored interval and actual dates on hover. January-start contracts anchor to the preceding calendar year; other fixed contracts anchor to the delivery year. Seasonal Difference is labelled separately from a same-day spread. Unqualified multi-year Spot/Rolling prices remain visible; choose year-specific entries when a seasonal Difference would otherwise be ambiguous.
- Exact benchmark Spot is required for Basis. S10TC and S11TC remain distinct; no contract or historical index is silently relabelled. Both are searchable when supplied by the feed. No unconfirmed clearing-house conversion of existing trades is invented.
- Recent BFA Quotes includes latest price/date, 1D and 5D absolute and percentage changes, plus the existing recent daily marks.
- Market Research retains the four automatic heatmaps and existing independent signal validation. Historical price changes support 1/5/10/20-session changes. Correlation is not presented as predictive accuracy.
- Browser preferences now restore over temporary loading defaults. Module settings are independent; Reset preferences restores defaults. An open live app checks the saved market-data revision every 120 seconds and rerenders dependent views on change. Refresh reads GitHub only and never starts Baltic collection.
- Missing archive years no longer discard other available years. Incomplete coverage is labelled, incomplete views are not cached as complete, and missing-file reads have a short retry cache.

## Position Management

Simulation and Live Trading use independent private files on the existing ffa-positions branch:

- positions/accounts/simulation.json
- positions/accounts/live.json

Only Simulation falls back to the original positions/account.json. Existing records and settings are preserved, and the first Simulation edit creates the isolated file. Live starts empty. Merely viewing or switching accounts writes nothing. Old browser drafts are copied only into Simulation.

Save Trades submits new fills; Save Changes under Trade History submits original-ID edits and confirmed deletions. Successful saves clear only that section's submitted draft and update all positions, costs, P&L charts, risk and export. Failures retain drafts; no automatic upload or timed retry is enabled. Concurrent edits retain the existing three-way merge and idempotent receipts.

Contract P&L defaults to Current Position; All History remains available. Full close ends a cycle, reopening starts another, and reversals allocate fill fees between closing and opening quantities. Account charts always retain the complete account ledger. Daily Realized and Daily Unrealized are calculated separately and included in historical export. Trading Realized is ledger P&L net of fees, not clearing cash/variation margin. Quantity is actual days for USD/day or actual tonnes for USD/tonne, multiplier 1; unverified lots or units are rejected.

## Private automatic jobs

Local workflow definitions are ready:

- collect.yml: 0 22 * * * UTC = 06:00 Beijing.
- audit.yml: 0 0 * * * UTC = 08:00 Beijing.

The audit checks separate actual Spot/BFA dates and previously observed active monthly families. Only delayed vessel feeds are retried because the existing Baltic endpoint supplies a combined vessel feed. It checks dates again after the retry; failed or delayed assessments remain explicitly flagged. A successful HTTP/job run does not establish freshness. Calendars are verified for 2026 and 2027; unknown years report Unknown calendar.

Calendar sources: [Baltic non-publication dates](https://www.balticexchange.com/en/data-services/market-information0/holidays---non-publications.html). Spot and BFA have different Christmas closures. GitHub scheduled execution can be delayed; these are configured start times, not a guarantee of execution at the exact minute.

## Upload packages — not uploaded by this task

1. FFA-upload-ready.zip → public mymvigor/baltic-ffa-demo repository root.
2. FFA-private-update.zip → PRIVATE mymvigor/baltic-ffa-dashboard repository root. Includes collection/audit workers, forecast worker/runtime and the private migration workflow/source backup. Never extract this package into the public frontend repository.

The private repository needs Actions enabled with Contents read/write, the existing BALTIC_API_KEY or per-vessel BALTIC_KEY_* and BALTIC_FEED_* secrets, plus the existing BALTIC_ROLL_MAP where required. The public app needs its existing read token and private repository settings. Position saves additionally require server-side positions_writer_token (private repository Contents read/write); positions_reader_token may be set separately. Keep both tokens in Streamlit Secrets, never in committed files. Existing forecast-writer settings remain unchanged.

## Validation

The frontend regression suite, backend regression suite and additional focused checks cover formulas, rolling boundaries, account isolation, cycles, fee splits, history edits, separate manual saves, lost-response recovery, risk restrictions, preferences and archive gaps. A real stored-data check uses available 2021–2026 history through 13 Nov 2026, including PMX/SMX JAN27, PMX JAN27/FEB27, DEC26/DEC25 overlays and an independent 60-quote statistical-band calculation. Client component checks cover isolated drafts, batch validation, manual retry and confirmed deletion.

These establish tested implementation behaviour and arithmetic on the checked cases. They do not prove prediction profitability or complete a native-browser/remote-GitHub end-to-end validation. Online actions, private writes, actual 06:00/08:00 execution and final online migration reconciliation still require deployment and access.
