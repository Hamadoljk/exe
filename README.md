# EO Intelligence — Arabic / English live market analyzer

Read-only Expert Option token-connected chart, market catalog, and technical analysis. **No automated trade execution.**

## Features (v3)

- Shows the **full** market names with wrapping and tooltips, alongside the broker-provided payout and small historical sparkline. Requested assets from the screenshots are listed as unavailable if the broker token does not return them; no prices are fabricated.
- **Every 2 seconds** the selected market view polls `GET /api/live/{id}`. A read-only WebSocket subscription delivers candles when the broker sends them; the chart updates on real packets. If no tick arrives, it falls back to refreshing that market's history roughly every 8 seconds. A 2-second UI check is *not* a promise that the broker changes its quote every 2 seconds.
- Continuously scans **all active markets** in background, in 1-, 5-, and 15-minute rounds. The selected market gets refresh priority. Data may be incomplete until the full scan finishes.
- Trend state uses EMA9/21/50, MACD and RSI; ranges and volatility use ATR and realized return volatility. Technical timeframe selection selects the most internally consistent **available** interval, not necessarily the most profitable one.
- **Next candle scenario:** a tentative bullish/bearish/uncertain classification from completed candles, common candle patterns, trend/momentum and ATR. This is **not a prediction with validated success rate** and is not guaranteed.
- **Stable Markets:** dedicated search and filter across all active scanned assets. Sorted by a normalized low-volatility metric: 65% ATR% + 35% realized 1m return volatility. Lower volatility only means calmer movement, **not safer or guaranteed profitable trades**.
- Toggle Arabic ↔ English. Language is also passed to Groq/Gemini/OpenCode AI explanations. Broker token and account details stay server-side; AI receives only selected numeric candles and technical metrics.
- Password-only login, on-demand AI explanations, downloadable PNG chart/signal summary.
- No buy/sell endpoints, no execution or broker profit claims.

## Railway settings

Use Railway project `tranquil-integrity` service `exe`. Maintain these as **secret variables** (never source control): `DASHBOARD_PASSWORD`, `EXPERT_OPTION_TOKEN`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENCODE_API_KEY`.

Other variables: `EO_AUTHORIZED=1` only if you are authorized to use this session, `AI_ANALYSIS_ENABLED=1` to allow AI calls, `AI_PROVIDER=auto` plus optional provider model names.

The unofficial source package is pinned to a commit and needs `src/eo_adapter.py` to repair its broken upstream constructor and its outdated WebSocket header keyword. TLS validation remains enabled.

Test locally: `pip install -r requirements.txt`, `python -m unittest discover -s tests -v`, `python main.py`. Railway's Dockerfile also runs the test suite during build.
