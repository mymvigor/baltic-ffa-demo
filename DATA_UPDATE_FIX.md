# Market update and gap-recovery fix

## Corrected in code

- Restored the global **Update market data** button. With `github_actions_token`, it starts Baltic Latest on the private repository's actual default branch and tracks the job. Without that token it still reloads saved GitHub quotes and explicitly explains that collection is not configured.
- Accept GitHub dispatch responses with run details (200) and empty success (204). Completed/failed jobs no longer block retry for ten minutes. Disabled/missing workflows and insufficient Actions permission are reported clearly.
- Keep the global control available even when the first market read fails; retry the initial read every two minutes. Invalidate all dependent market views after collection, retaining preferences, transactions and forecast archives.
- The worker now detects internal publication-date gaps, not just the latest date. It checks recent internal gaps over 90 calendar days and trailing outages from the last known quote, using verified Spot/BFA calendars. Newly listed contracts are checked from their first observed date. Long-closed/replaced Spot sources are not assumed to publish forever.
- Historical data is requested using Baltic's documented inclusive `from` / `to` parameters, in batches of at most 31 calendar days, up to 12 per vessel/run. Failed or unfinished requests retain a recovery cursor for the next run. Latest quotes and successfully recovered rows are kept even when a later historical request fails.
- Existing quote identities and revision handling prevent duplicate dates/contracts, preserving real historical rolling-contract delivery identities. Historical receipt timestamps remain the actual recovery time; no forecast is fabricated as having been generated on a missed date.
- After recovery, check actual dates again. Missing days, denied history access and failed collection remain visibly Delayed/Failed; job/HTTP success alone is insufficient. Unknown contract dates no longer crash page freshness checks.

## Required deployment — TWO repositories

1. Extract **FFA-upload-ready.zip** into the public frontend repository and upload it as usual.
2. Extract **FFA-private-update.zip** into the PRIVATE `mymvigor/baltic-ffa-dashboard` repository's default code branch and upload. Do not put this private package in the public repository.
3. Ensure private Actions is enabled; Baltic Latest and the 08:00 audit must be active on the default branch. Keep the configured 06:00 Beijing (`0 22 * * *` UTC) and 08:00 Beijing (`0 0 * * *` UTC) schedules. GitHub can delay scheduled starts.
4. Retain `BALTIC_API_KEY` / per-vessel keys, `BALTIC_FEED_*` and existing mapping secrets in private Actions. The job's GITHUB_TOKEN needs Contents read/write.
5. In Streamlit Secrets, retain `github_repo` and `github_reader_token`, and configure `github_actions_token` with access to the private repository and Actions read/write. Never send tokens in chat or put them in committed code.

Updating the frontend alone does not install or repair the automatic collection job.

## How missing days are restored

Normal missed days: click Update market data, or let the next 06:00 / 08:00 job run. Internal holes are detected even if a more recent quote already exists. Existing records are not cleared first. Pending failures resume on a later run.

An older specific interval: open the PRIVATE repository → Actions → Baltic Latest → Run workflow, set `from_date` and optional `to_date` in YYYY-MM-DD format. No extra frontend date controls are needed. Equivalent server command:

```text
python collect.py --force --from-date 2026-11-16 --to-date 2026-12-11
```

For one vessel, append `--vessel PMX` (or SMX / HDY / CAPE). Explicit ranges also cover older gaps outside the automatic 90-day internal-gap scan. Extremely long ranges are bounded per run and resume rather than issuing an unbounded request.

If Baltic denies historical access (for example HTTP 403), the tool cannot manufacture those observations. Restore the appropriate historical entitlement/API key, then retry. Alternatively export the missing real dates from Baltic and use the existing CSV/Excel market-data import; do not forward-fill prices or invent past forecast records. If a provider actually has no quote for a scheduled date, the gap remains flagged for review.

## Checks and online limits

Targeted checks cover unchanged-marker internal gaps, successful recovery, retained latest data after a denied history request, recovery retry/idempotence, weekends/listing dates, dispatch 200/204, actual default branch, immediate retry after failed jobs, the global button during first-read failures, unresolved dates, cache refresh and same-day market revisions. No broad repeated forecast/position retesting was performed.

The connector returns 404 for the private repository, but subsequent read-only browser inspection using the existing login verified the deployed frontend, private workflow configuration and the failed collection log. The online code still predates this update; the independent audit workflow is absent. Four vessel feeds failed with a generic network-connection error. No online workflow, Secret or code was changed. The updated local status separates current quote dates from a failed attempt, and network diagnostics now distinguish DNS/TLS/connect/read failures with bounded retries. See the local ONLINE_INSPECTION.md for the private evidence links.

Sources: [Baltic Market Data API guide, date filters and errors](https://www.balticexchange.com/content/dam/balticexchange/consumer/documents/data-services/documentation/api/MarketDataAPI.pdf), [GitHub workflow API](https://docs.github.com/en/rest/actions/workflows).
