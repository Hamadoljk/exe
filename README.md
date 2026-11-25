# EO / Market Intelligence — read-only analyzer

Arabic, responsive FastAPI dashboard for Expert Option market OHLC data retrieved **only through the user's authorized session token**, with technical trends and ranging-market detection.

## Features
- All assets returned by the platform via `assets` are listed, including closed ones. The names from the user's screenshots are prioritized; requested names missing from the token response are labelled **unavailable** without fabricated prices or payouts.
- Continuous market scanning of active assets. 1-, 5- and 15-minute candles are scanned in rounds, with selected assets prioritized. It may take time to scan large lists.
- Trend/ranging/quiet/high-volatility classification from EMA9, EMA21, EMA50, MACD, RSI, ATR and return volatility. WAIT is shown when the evidence is not sufficient.
- A technical default timeframe is selected using the available valid candle intervals. The optional AI report chooses between available frames, explains the findings and generates a market chart snapshot with a direction arrow.
- Groq, Gemini and OpenCode Zen are available through Railway Variables. AI requests are on-demand for the selected asset and cached to avoid unnecessary provider costs.
- Password-only browser login; no username field. Backend has no trade execution endpoint. The broker WebSocket messages are allowlisted, with only market-data requests.

## Railway Variables
`DASHBOARD_PASSWORD`: unique strong password
`EXPERT_OPTION_TOKEN`: authorized EO session token
`EO_AUTHORIZED=1`: enable only when authorized
`EXPERT_OPTION_SERVER=EUROPE`
`AI_ANALYSIS_ENABLED=1`: enable optional AI calls
`AI_PROVIDER=auto`
`GROQ_API_KEY` / `GEMINI_API_KEY` / `OPENCODE_API_KEY`: configured privately on Railway. Do not put values in source, chat or GitHub.

Optional model IDs: `GROQ_MODEL=llama-3.3-70b-versatile`, `GEMINI_MODEL=gemini-2.5-flash`, `OPENCODE_MODEL=mimo-v2.5-free`. Pricing, quotas and model identifiers can change.

## Debugging
After deployment, sign in and view the connection status on the dashboard. A safe error code is returned by `/api/status`; it contains no token value. Railway runtime logs contain only the stage and error **type**, not exception messages.

The pinned unofficial library has an upstream constructor bug and uses an obsolete `websockets` keyword; `src/eo_adapter.py` repairs both without weakening TLS checks. If the platform denies unauthorised sessions or changes protocol, the application must show an explicit error rather than fabricated trading data.

No trade commands, success percentages, or guaranteed forecasts are provided. The profit % displayed beside a market is the platform's quoted payout, not probability of profit. The strength /100 reflects agreement of technical indicators, not calibrated success accuracy.
