"""Telegram NEXUS AI: read-only EO candle research via the existing Railway service.

No order placement, no broker transactions, no invented market availability.
Telegram tokens are read from Railway environment variables only.
"""
import asyncio
import hashlib
import hmac
import html
import logging
import math
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from src.intervals import aggregate
from src.market_scan import measures
from src.microstructure import candle_report
from src.signals import analyze
from src.telegram_ensemble import multi_review, format_multi, configured_models

LOG = logging.getLogger("uvicorn.error")
KUWAIT = ZoneInfo("Asia/Kuwait")
CHOICES = ("all", "forex", "otc", "index", "other")
MODES = ("normal", "lo")
PERIODS = (30, 60, 15, 300, 5, 900)
READ_ONLY_NOTE = "⚠️ بحث تجريبي غير مُعاير، ليس توصية تداول أو ضماناً لنتيجة الشمعة."
TOKEN_PATTERN = re.compile(r"^[0-9]{6,15}:[A-Za-z0-9_-]{25,}$")


def secret_for(token):
    return hashlib.sha256(("telegram-webhook-cyper-v1:" + token).encode()).hexdigest()


def telegram_token():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    return token if TOKEN_PATTERN.fullmatch(token) else ""


def get_category(name):
    s = name.lower()
    if "otc" in s:
        return "otc"
    if any(x in s for x in ("index", "smarty", "luxury", "football")):
        return "index"
    if re.search(r"\b[A-Z]{3}/[A-Z]{3}\b", name.upper()) or "forex" in s:
        return "forex"
    return "other"


def active_assets(assets, category="all"):
    chosen = [a for a in assets if a.get("active") and isinstance(a.get("id"), int)]
    if category != "all":
        chosen = [a for a in chosen if get_category(str(a.get("name", ""))) == category]
    return chosen


def inline_menu(assets, mode, category="all", page=0):
    if mode not in MODES or category not in CHOICES:
        return {"inline_keyboard": []}
    filtered = active_assets(assets, category)
    max_page = max(0, (len(filtered) - 1) // 16)
    page = max(0, min(page, max_page))
    rows = []
    for a in filtered[page * 16:(page + 1) * 16]:
        name = str(a.get("name", a["id"]))[:46]
        rows.append([{"text": "📊 " + name, "callback_data": "a:%s:%d" % (mode, a["id"])}])
    arrows = []
    if page > 0:
        arrows.append({"text": "⬅️ السابق", "callback_data": "p:%s:%s:%d" % (mode, category, page-1)})
    if page < max_page:
        arrows.append({"text": "التالي ➡️", "callback_data": "p:%s:%s:%d" % (mode, category, page+1)})
    if arrows:
        rows.append(arrows)
    rows.append([{"text": "🏠 الأقسام", "callback_data": "h:" + mode}])
    return {"inline_keyboard": rows}


def home_menu(mode):
    return {"inline_keyboard": [
        [{"text": "📊 أول 16 / جميع الأسواق", "callback_data": "p:%s:all:0" % mode}],
        [{"text": "💱 Forex", "callback_data": "p:%s:forex:0" % mode},
         {"text": "🌙 OTC", "callback_data": "p:%s:otc:0" % mode}],
        [{"text": "🤖 AI / Luxury / Index", "callback_data": "p:%s:index:0" % mode},
         {"text": "🧰 أخرى", "callback_data": "p:%s:other:0" % mode}],
        [{"text": "⚡ LO", "callback_data": "h:lo"},
         {"text": "📈 عادي", "callback_data": "h:normal"}],
    ]}


def select_candles(asset_id, frame_cache, market_cache, now):
    raw = {}
    for tf in (5, 60, 300, 900):
        item = frame_cache.get(asset_id, {}).get(tf) or {}
        rows = item.get("candles") or []
        if not rows:
            stored = market_cache.get((asset_id, tf))
            rows = stored[1] if stored and len(stored) >= 2 else []
        raw[tf] = list(rows[-500:])
    for target, source in ((15, 5), (30, 5)):
        raw[target] = aggregate(raw[source], source, target, now)
    return raw


def measure_market(asset_id, frame_cache, market_cache, now=None, mode="normal"):
    """Pure read of real historical cache; no network/async/order calls.

    A scenario is displayed only with fresh, contiguous COMPLETED broker OHLC,
    aligned technical trend, candle bodies, and multiple descriptive votes.
    Even a non-WAIT scenario is unverified and is not an order instruction.
    """
    now = time.time() if now is None else now
    if mode not in MODES:
        raise ValueError("Unknown analysis mode")
    raw = select_candles(asset_id, frame_cache, market_cache, now)
    found = []
    for tf in PERIODS:
        values = {}
        for bar in raw.get(tf, []):
            try:
                t = int(bar["time"])
                o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
                if t % tf or t + tf > now or not all(math.isfinite(v) and v > 0 for v in (o,h,l,c)):
                    continue
                if not l <= min(o,c) <= max(o,c) <= h:
                    continue
                values[t] = {"time": t, "open": o, "high": h, "low": l, "close": c}
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
        rows = [values[t] for t in sorted(values)]
        if len(rows) < 60:
            continue
        tail = []
        for bar in reversed(rows):
            if tail and tail[-1]["time"] - bar["time"] != tf:
                break
            tail.append(bar)
        tail.reverse()
        if len(tail) < 60 or now - (tail[-1]["time"] + tf) > max(10, 1.5*tf):
            continue
        tech = analyze(tail, now=now, timeframe=tf)
        micro = candle_report(tail, tf, now=now)
        if not tech["indicators"] or micro["status"] != "available":
            continue
        votes = measures(tail, tech)
        up = sum(v == "UP" for v in votes.values())
        down = sum(v == "DOWN" for v in votes.values())
        ind = tech["indicators"]
        trend = tech["trend"]
        direction = "UP" if trend == "up" else "DOWN" if trend == "down" else "WAIT"
        last = micro["bars"][-1]
        previous = micro["bars"][-2]
        atr = float(ind.get("ATR%", 0))
        rsi = float(ind.get("RSI", 50))
        agreement = up if direction == "UP" else down if direction == "DOWN" else 0
        opposition = down if direction == "UP" else up if direction == "DOWN" else 7
        strict = mode == "lo"
        valid = (
            tech["regime"] == "trending"
            and micro["regime"] == "directional"
            and micro["direction"] == direction.lower()
            and micro["efficiency"] >= (0.60 if strict else 0.52)
            and agreement >= (5 if strict else 4)
            and opposition <= 1
            and 0.008 <= atr <= 1.4
            and (53 <= rsi <= 70 if direction == "UP" else 30 <= rsi <= 47)
            and last["direction"] == direction.lower()
            and last["body_pct"] >= (32 if strict else 22)
            and (previous["direction"] == direction.lower() if strict else True)
        )
        found.append({"frame": tf, "direction": direction, "can_observe": bool(valid),
                      "trend": trend, "regime": tech["regime"], "micro": micro,
                      "indicators": ind, "votes": votes, "up": up, "down": down,
                      "pattern": last["pattern"], "last_candle": tail[-1]["time"] + tf,
                      "last_close": tail[-1]["close"], "samples": len(tail),
                      "support": micro["support"], "resistance": micro["resistance"],
                      "recent_ohlc": tail[-8:]})
    if not found:
        return {"status": "NO TRADING", "reason": "لا توجد 60 شمعة مكتملة ومتتابعة وحديثة على إطار مدعوم.",
                "frame": None, "validated": False}
    # LO favors 30s only when complete 5-second broker history exists.
    # Otherwise use a genuinely available frame; do not claim a 30s forecast.
    best = next((x for x in found if x["can_observe"]), None)
    if best is None:
        best = found[0]
    return dict(best, frames=found, status=("OBSERVE" if best["can_observe"] else "NO TRADING"),
                reason=("قراءة فنية متوافقة لكنها غير مُعايرة." if best["can_observe"] else
                        "تضارب/تذبذب/زخم غير ملائم في شموع مكتملة."),
                validated=False)


def format_report(asset, data, mode="normal", now=None):
    now = time.time() if now is None else now
    k_time = datetime.fromtimestamp(now, KUWAIT).strftime("%H:%M:%S")
    name = html.escape(str(asset["name"]))
    frame = data.get("frame")
    label = (("%d ثانية" % frame) if frame and frame < 60 else
             ("%d دقيقة" % (frame // 60)) if frame else "غير متاح")
    title = ("⚡ LO" if mode == "lo" else "📊 NORMAL")
    lines = [
        "🤖 <b>NEXUS AI · EO Research</b>",
        "📊 السوق: <b>%s</b>" % name,
        "⚡ الوضع: <b>%s</b>" % title,
        "⏱️ الكويت: %s" % k_time,
        "🕯️ إطار الشموع: <b>%s</b> (ليس مدة صفقة)" % label,
    ]
    if data["status"] != "OBSERVE":
        lines += ["🚫 <b>NO TRADING — لا تداول حالياً</b>",
                  "🔎 " + html.escape(data["reason"])]
    else:
        scenario = ("🟢 صعود / BUY scenario" if data["direction"] == "UP" else "🔴 هبوط / SELL scenario")
        lines.append("🔭 السيناريو الفني: <b>%s</b>" % scenario)
        lines.append("🎯 الحالة: <b>UNVERIFIED · قراءة لا تعني فتح صفقة</b>")
    if frame:
        mc = data["micro"]
        ind = data["indicators"]
        last = mc["bars"][-1]
        trend = {"up":"صاعد","down":"هابط","sideways":"عرضي"}.get(data["trend"],"غير واضح")
        lines += [
            "📈 الاتجاه: %s | السوق: %s" % (trend, html.escape(data["regime"])),
            "📉 تذبذب الشموع: %.4f%% · كفاءة الاتجاه: %.2f" % (mc["volatility_pct"], mc["efficiency"]),
            "🕯️ آخر شمعة مكتملة: %s · جسم %.0f%% · ظل علوي %.0f%% · سفلي %.0f%%" %
                (last["pattern"], last["body_pct"], last["upper_wick_pct"], last["lower_wick_pct"]),
            "📊 RSI %s · ATR %s%% · MACD %s" %
                (ind.get("RSI", "—"), ind.get("ATR%", "—"), ind.get("MACD", "—")),
            "🧮 تطابق 7 قراءات فنية: ↑%d | ↓%d | ⚪%d" %
                (data["up"], data["down"], max(0, 7-data["up"]-data["down"])),
            "📍 دعم: %s | مقاومة: %s" % (data["support"], data["resistance"]),
            "🕓 إغلاق آخر شمعة: " + datetime.fromtimestamp(data["last_candle"], KUWAIT).strftime("%H:%M:%S")
        ]
    lines.append(READ_ONLY_NOTE)
    return "\n".join(lines)


class NEXUSTelegram:
    def __init__(self, market, frame_cache, market_cache, queue=None):
        self.market = market
        self.frame_cache = frame_cache
        self.market_cache = market_cache
        self.queue = queue
        self.seen = {}
        self.last_analysis = {}
        self.active_chats = set()

    @staticmethod
    async def request(method, payload):
        token = telegram_token()
        if not token:
            return False
        url = "https://api.telegram.org/bot" + token + "/" + method
        try:
            async with httpx.AsyncClient(timeout=9) as client:
                response = await client.post(url, json=payload)
            response.raise_for_status()
            return bool(response.json().get("ok"))
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            # Do not log URLs or exception strings: the bot token is in the URL.
            LOG.warning("Telegram API %s: %s", method, type(exc).__name__)
            return False

    async def startup(self):
        token = telegram_token()
        if not token:
            LOG.info("NEXUS Telegram disabled: TELEGRAM_BOT_TOKEN is not configured")
            return
        base = os.getenv("TELEGRAM_PUBLIC_URL") or "https://loishere.up.railway.app"
        if not base.startswith("https://") or "/" in base[8:].strip("/"):
            LOG.warning("Invalid Telegram public URL")
            return
        await self.request("setWebhook", {
            "url": base.rstrip("/") + "/telegram/webhook",
            "secret_token": secret_for(token),
            "allowed_updates": ["message", "callback_query"],
            "max_connections": 4,
            "drop_pending_updates": False,
        })
        await self.request("setMyCommands", {"commands": [
            {"command": "start", "description": "الأسواق والتحليل الفني"},
            {"command": "lo", "description": "LO - سيناريو الشمعة / NO TRADING"},
            {"command": "markets", "description": "اختر السوق"},
            {"command": "help", "description": "المساعدة"},
            {"command": "models", "description": "النماذج المستخدمة بالتحليل"},
        ]})

    @staticmethod
    def allowed(chat):
        if chat.get("type") != "private":
            return False
        configured = os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
        if not configured:
            return True
        return str(chat.get("id")) in {x.strip() for x in configured.split(",") if x.strip()}

    async def send(self, chat_id, text, markup=None, message_id=None):
        payload = {"chat_id":chat_id, "text": text[:4000], "parse_mode":"HTML",
                   "disable_web_page_preview":True}
        if markup:
            payload["reply_markup"] = markup
        if message_id:
            payload["message_id"] = message_id
        method = "editMessageText" if message_id else "sendMessage"
        ok = await self.request(method, payload)
        if not ok and message_id:
            payload.pop("message_id", None)
            return await self.request("sendMessage", payload)
        return ok

    def warm(self, asset_id):
        if self.queue is not None:
            try:
                self.queue.put_nowait((asset_id, 60))
            except asyncio.QueueFull:
                pass

    async def menu(self, chat_id, mode, category=None, page=0, message_id=None):
        if self.market.status != "connected":
            await self.send(chat_id, "🔌 بيانات EO غير متصلة الآن.\n🚫 NO TRADING", message_id=message_id)
            return
        assets = active_assets(self.market.assets, category or "all")
        if category:
            title = ("⚡ LO" if mode == "lo" else "📊 NORMAL")
            text = "🤖 <b>NEXUS AI</b> · %s\n📂 %s | %d سوق فعلي متاح\nاختر السوق 👇" % (
                title, category.upper(), len(assets))
            await self.send(chat_id, text, inline_menu(self.market.assets, mode, category, page), message_id)
        else:
            await self.send(chat_id,
                "🤖 <b>NEXUS AI</b>\nاختر قسم الأسواق للتحليل.\n"
                "📊 NORMAL: تحليل شمعة بشمعة\n⚡ LO: فلترة أقوى أو NO TRADING\n"
                "📡 المصدر: EO Broker · بيانات حقيقية فقط",
                home_menu(mode), message_id)

    async def analysis(self, chat_id, mode, asset_id):
        asset = next((a for a in self.market.assets if a.get("id")==asset_id and a.get("active")), None)
        if self.market.status != "connected" or asset is None:
            await self.send(chat_id, "🚫 NO TRADING · السوق غير متاح الآن.")
            return
        now = time.monotonic()
        if chat_id in self.active_chats:
            await self.send(chat_id, "⏳ جاري تحليل سابق لنفس المحادثة، انتظر النتيجة.")
            return
        if now - self.last_analysis.get(chat_id, 0) < 15:
            await self.send(chat_id, "⏳ انتظر قليلاً قبل إعادة التحليل لحماية حصة API.")
            return
        self.last_analysis[chat_id] = now
        self.active_chats.add(chat_id)
        try:
            try:
                result = await asyncio.wait_for(asyncio.to_thread(
                    measure_market, asset_id, self.frame_cache, self.market_cache, time.time(), mode), timeout=8)
            except (asyncio.TimeoutError, ValueError, TypeError, KeyError, OverflowError):
                result = {"status": "NO TRADING", "reason": "تعذر تجهيز شموع مكتملة للتحليل.",
                          "frame": None}
            if not result.get("frame"):
                self.warm(asset_id)
            if result.get("frame"):
                await self.send(chat_id, "🔬 <b>NEXUS AI</b>\n"
                    "جاري مراجعة الشموع والزخم عبر النماذج المفعلة. قد يستغرق التحليل بعض الوقت…")
            try:
                review = await asyncio.wait_for(multi_review(
                    asset, dict(result, mode=mode)), timeout=65)
            except (asyncio.TimeoutError, ValueError, KeyError, TypeError):
                review = {"status": "NO TRADING", "reason": "تعذر إتمام مراجعة النماذج.",
                          "count": 0, "attempted": 0, "providers": 0, "agreed": 0, "reviews": []}
            final = dict(result)
            if result["status"] == "OBSERVE" and review["status"] != "OBSERVE":
                final["status"] = "NO TRADING"
                final["reason"] = review["reason"]
            text = format_report(asset, final, mode)
            text += "\n" + format_multi(review)
            await self.send(chat_id, text, {"inline_keyboard": [
                [{"text": "🔄 حلل مرة ثانية", "callback_data": "a:%s:%d" % (mode, asset_id)}],
                [{"text": "📋 الأسواق", "callback_data": "p:%s:all:0" % mode},
                 {"text": "⚡ LO" if mode != "lo" else "📊 NORMAL",
                  "callback_data": "a:%s:%d" % ("lo" if mode != "lo" else "normal", asset_id)}]
            ]})
        finally:
            self.active_chats.discard(chat_id)

    async def handle(self, update):
        if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
            return
        now = time.monotonic()
        self.seen = {k:v for k,v in self.seen.items() if now-v < 180}
        uid = update["update_id"]
        if uid in self.seen:
            return
        self.seen[uid] = now
        message = update.get("message")
        callback = update.get("callback_query")
        if callback:
            source = callback.get("message") or {}
            chat = source.get("chat") or {}
            user = callback.get("from") or {}
            if not self.allowed(chat) or str(user.get("id")) != str(chat.get("id")):
                return
            chat_id = chat["id"]
            await self.request("answerCallbackQuery", {"callback_query_id":callback["id"]})
            command = str(callback.get("data",""))[:64].split(":")
            if command[0]=="h" and len(command)==2 and command[1] in MODES:
                await self.menu(chat_id, command[1], message_id=source.get("message_id"))
            elif command[0]=="p" and len(command)==4 and command[1] in MODES and command[2] in CHOICES and command[3].isdigit():
                await self.menu(chat_id, command[1], command[2], min(100, int(command[3])), source.get("message_id"))
            elif command[0]=="a" and len(command)==3 and command[1] in MODES and command[2].isdigit():
                await self.analysis(chat_id,command[1],int(command[2]))
            return
        if not message:
            return
        chat = message.get("chat") or {}
        if not self.allowed(chat):
            return
        chat_id = chat["id"]
        content = str(message.get("text","")).strip().split()
        if not content:
            return
        cmd = content[0].split("@")[0].lower()
        if cmd in ("/start","/markets","/help"):
            await self.menu(chat_id, "normal")
        elif cmd == "/lo":
            if len(content)>1 and content[1].isdigit():
                await self.analysis(chat_id,"lo",int(content[1]))
            else:
                await self.menu(chat_id,"lo")
        elif cmd == "/models":
            models = configured_models()
            lines = ["🧠 <b>NEXUS AI · النماذج المشاركة</b>"]
            if not models:
                lines.append("لا توجد نماذج مفعّلة قابلة للاستخدام حالياً.")
            else:
                lines += ["• " + html.escape(p + " · " + m) for p, m in models]
            lines.append("تُستدعى النماذج ضمن الحصة المحددة؛ لا يتم تنفيذ صفقات.")
            await self.send(chat_id, "\n".join(lines))
        elif cmd == "/analyze":
            if len(content)>1 and content[1].isdigit():
                await self.analysis(chat_id,"normal",int(content[1]))
            else:
                await self.menu(chat_id,"normal")
        else:
            await self.send(chat_id,"استخدم /start لفتح الأسواق أو /lo للتحليل المشدد.")
