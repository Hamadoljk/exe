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
