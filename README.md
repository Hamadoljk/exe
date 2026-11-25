# EO Market Intelligence

An Arabic responsive dashboard built with FastAPI to analyze Expert Option OHLC candles with read-only technical rules and optional explanations from Groq, Gemini or OpenCode Zen.

## Deploy

The Railway service is connected to `Hamadoljk/exe` main branch. Railway builds the app from the included Dockerfile. Health check: `/health`. No private keys are checked into GitHub.

Set **Railway Variables** on service `exe`:

| Name | Value |
|---|---|
| `DASHBOARD_PASSWORD` | Your own unique strong password |
| `EXPERT_OPTION_TOKEN` | Your authorized session token |
| `EO_AUTHORIZED` | `1` ONLY after verifying the platform permits this connection |
| `EXPERT_OPTION_SERVER` | `EUROPE` |
| `AI_ANALYSIS_ENABLED` | `1` only after adding a provider key and reviewing its billing |
| `AI_PROVIDER` | `auto` or `groq` / `gemini` / `opencode` |
| `GROQ_API_KEY` | Optional Groq API key |
| `GEMINI_API_KEY` | Optional Google Gemini API key |
| `OPENCODE_API_KEY` | Optional OpenCode Zen API key |

Optional model IDs: `GROQ_MODEL=llama-3.3-70b-versatile`, `GEMINI_MODEL=gemini-2.5-flash`, `OPENCODE_MODEL=deepseek-v4-flash-free`. Provider availability, cost and model identifiers may change. OpenCode means the OpenCode **Zen** API, not the local terminal coding agent.

Generate a Railway domain in service networking. Sign in with HTTP Basic username `admin` and your `DASHBOARD_PASSWORD`.

## Safety & testing

- All API requests to Expert Option are gated by `EO_AUTHORIZED=1`. The connection uses the third-party `ExpertOptionsToolsV2` Python library pinned to a source commit. The application blocks non-allowlisted outbound messages, but this does not independently establish the platform permits unofficial access.
- The dashboard **never places trades**. It reads assets and candles and computes rules-based indicators (EMA, RSI, MACD).
- AI explanation runs only on user request and only sends asset ID, last numeric OHLC candles, the indicator readings, and a rule-derived label to the chosen provider. No Expert Option token, cookies, user profile or account details are included.
- Technical CALL/PUT/WAIT indicators are not trained AI predictions. No backtesting or live market access has been verified; do not interpret the output as an odds estimate or guarantee.
- `DASHBOARD_PASSWORD` is mandatory. Leave all API keys in Railway Variables, not GitHub. API usage may incur provider fees.
- Local: `pip install -r requirements.txt`, `python main.py`. Unit tests: `pip install httpx` then `python -m unittest discover -s tests -v`.
