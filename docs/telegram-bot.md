# NEXUS AI Telegram bot (Railway)

Integrates with the **existing** FastAPI service without starting a second service.
- Telegram BotFather -> create a bot -> keep the token private.
- In existing Railway exe service > Variables, set TELEGRAM_BOT_TOKEN (BotFather token).
- Redeploy: startup automatically calls Telegram setWebhook over HTTPS at https://loishere.up.railway.app/telegram/webhook, with secret_token derived from the token (no need to publish it).
- Message the new bot /start (categories/market menu) or /lo (stricter 5/15/30/60s+ candle analysis).
- Optional TELEGRAM_ALLOWED_CHAT_IDS: comma-separated Telegram numeric chat IDs to restrict who can request analysis. If unset, any *private* Telegram chat may use the bot; do not publicize the bot unless that is intended. It never accesses account funds or places orders.
- Optional TELEGRAM_PUBLIC_URL if public URL changes (HTTPS only; no path). Default is https://loishere.up.railway.app.
- /api/telegram-status requires existing dashboard session and reveals *only* configured state, never credentials.

The bot reads only cached broker OHLC; no demo prices or inferred market availability.
Analysis requires at least 60 contiguous, valid, **completed**, fresh real candles.
Seven descriptive indicators and latest candle patterns are evaluated independently of Telegram.
If conditions disagree / feed is stale, it replies NO TRADING. Otherwise it provides a clearly **unverified directional scenario**, not a guarantee or trade instruction.
A 30-second candle interval is not a trade expiry. No auto-order capability is present.
The bot cannot respond on Telegram until the user provides their own BotFather token in Railway.


## NEXUS AI multi-model research v2

- /start and /lo now compare independent descriptive reviews from all *configured and usable* provider/model entries: Groq, Gemini, and free OpenCode when supported.
- /models shows which model IDs will be called without exposing API keys.
- **Do not indiscriminately call every model in the providers' live catalogs.** There may be dozens, some paid. By default up to three model calls per analysis (at most six via explicit configuration), two simultaneous calls, and 75 calls per process rolling 24h. Model responses can take ~24 seconds each.
- TELEGRAM_AI_GROQ_MODELS, TELEGRAM_AI_GEMINI_MODELS, TELEGRAM_AI_OPENCODE_MODELS: optional comma-separated explicit model ID allowlists, at most two per provider.
- TELEGRAM_AI_MAX_CALLS=3 by default (1..6); TELEGRAM_AI_DAILY_CALL_LIMIT=75 by default (0..500). A limit is per application process and resets on deployment.
- TELEGRAM_AI_ALLOW_PAID=1 is required for OpenCode non-free Zen models. **Not recommended if your budget is strictly free.**
- AI_ANALYSIS_ENABLED=1, keys and valid configured model IDs are required. Absent or unavailable models make the bot report NO TRADING instead of inventing a consensus.
- Only completed real EO candles are sent to models, and only sanitized market measurements. A model can veto a technical scenario, never create a new directional scenario from absent data.
- These are retrospective descriptive analyses. Next-candle direction, trade expiry or profits have NOT been validated. The bot cannot place trades.
- API free quotas and provider charging vary. The limits reduce exposure but do not guarantee that an API provider will not bill an account.
