# EO Intelligence — Arabic / English live market analyzer

Read-only Expert Option token-connected chart, market catalog, and technical analysis. **No automated trade execution.**

## Features (v4 — research edition)

- Shows the **full** market names with wrapping and tooltips, alongside the broker-provided payout and small historical sparkline. Requested assets from the screenshots are listed as unavailable if the broker token does not return them; no prices are fabricated.
- **Every 2 seconds** the selected market view polls `GET /api/live/{id}`. A read-only WebSocket subscription delivers candles when the broker sends them; the chart updates on real packets. If no tick arrives, it falls back to refreshing that market's history roughly every 8 seconds. A 2-second UI check is *not* a promise that the broker changes its quote every 2 seconds.
- Continuously scans **all active markets** in background, in 1-, 5-, and 15-minute rounds. The selected market gets refresh priority. Data may be incomplete until the full scan finishes.
- Trend state uses EMA9/21/50, MACD and RSI; ranges and volatility use ATR and realized return volatility. Technical timeframe selection selects the most internally consistent **available** interval, not necessarily the most profitable one.
- Directional trade signals remain disabled. The research journal records prospective tests of the baseline heuristic before the target candle begins; evaluates open-to-close direction only after it closes; and displays matches, misses, ties, missing and pending counts. This is not actual broker settlement or a validated return estimate.
- **Stable Markets:** dedicated search and filter across all active scanned assets. Sorted by a normalized low-volatility metric: 65% ATR% + 35% realized 1m return volatility. Lower volatility only means calmer movement, **not safer or guaranteed profitable trades**.
- Toggle Arabic ↔ English. Language is also passed to Groq/Gemini/OpenCode AI explanations. Broker token and account details stay server-side; AI receives only selected numeric candles and technical metrics.
- Password-only login, on-demand AI explanations, downloadable PNG chart/signal summary.
- No buy/sell endpoints, no execution or broker profit claims.

## Railway settings

Use Railway project `tranquil-integrity` service `exe`. Maintain these as **secret variables** (never source control): `DASHBOARD_PASSWORD`, `EXPERT_OPTION_TOKEN`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENCODE_API_KEY`.

Other variables: `EO_AUTHORIZED=1` only if you are authorized to use this session, `AI_ANALYSIS_ENABLED=1` to allow AI calls, `AI_PROVIDER=auto` plus optional provider model names.

The unofficial source package is pinned to a commit and needs `src/eo_adapter.py` to repair its broken upstream constructor and its outdated WebSocket header keyword. TLS validation remains enabled.

Test locally: `pip install -r requirements.txt`, `python -m unittest discover -s tests -v`, `python main.py`. Railway's Dockerfile also runs the test suite during build.

## Research journal

SQLite defaults to /tmp/eo-research.sqlite3. The container filesystem is ephemeral and records can disappear on redeploy. Use the dashboard's JSON export to preserve a summary. Optional RESEARCH_DB_PATH may point to an existing persistent mount; no new paid storage is provisioned. The journal is bounded to 30,000 resolved observations, with unresolved observations classified as missing after one day when the corresponding market is scanned. The recorded target is a future full candle; the baseline has not been optimized or validated. AI commentary describes historical evidence and uncertainty only. The dashboard never automatically enables directional signals, even if a small sample has a high match rate.
