"""Deterministic market-state analysis; labels are not calibrated probabilities."""
import math
import time
import pandas as pd

FRAMES = {60: "1 دقيقة", 300: "5 دقائق", 900: "15 دقيقة"}


def analyze(rows, now=None, timeframe=60, include_forming=False):
    now = time.time() if now is None else now
    valid = [r for r in rows if isinstance(r, dict) and r.get("time") is not None
             and (include_forming or r["time"] + timeframe <= now)]
    valid.sort(key=lambda r:r["time"])
    base = {"signal":"WAIT", "direction":"flat", "score":0, "strength":0,
            "timeframe":timeframe, "period_label":FRAMES.get(timeframe,str(timeframe)),
            "regime":"unknown", "trend":"unknown", "volatility":"unknown",
            "reason":"بيانات غير كافية أو قديمة", "indicators":{}, "samples":len(valid),
            "next_candle":{"direction":"flat","pattern":"insufficient_data","scenario":"not_available",
                           "expected_range_pct":None,"last_close":None}}
    if len(valid)<55 or now-valid[-1]["time"] > max(180,3*timeframe):
        return base
    s=pd.Series([float(r["close"]) for r in valid],dtype="float64")
    if not all(math.isfinite(v) for v in s) or (s<=0).any():
        return base
    e9=s.ewm(span=9,adjust=False).mean()
    e21=s.ewm(span=21,adjust=False).mean()
    e50=s.ewm(span=50,adjust=False).mean()
    macd=s.ewm(span=12,adjust=False).mean()-s.ewm(span=26,adjust=False).mean()
    macds=macd.ewm(span=9,adjust=False).mean()
    d=s.diff()
    g=d.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]
    l=(-d.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]
    rsi=50.0 if g==0 and l==0 else (100.0 if l==0 else 100-100/(1+g/l))
    highs=pd.Series([float(r["high"]) for r in valid])
    lows=pd.Series([float(r["low"]) for r in valid])
    previous=s.shift(1)
    tr=pd.concat([(highs-lows).abs(),(highs-previous).abs(),(lows-previous).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]
    atr_percent=float(atr/s.iloc[-1]*100)
    returns=s.pct_change().dropna()
    volatility=float(returns.tail(30).std()*100)
    spread=float(abs(e9.iloc[-1]-e21.iloc[-1]) / s.iloc[-1]*100)
    slope=float((e21.iloc[-1]-e21.iloc[-8]) / s.iloc[-1]*100)
    # Relative thresholds avoid interpreting tiny absolute price changes as trends.
    ranging = spread < max(atr_percent*.16, .005) and abs(slope)<max(atr_percent*.19,.005)
    if atr_percent < .005:
        regime="quiet"
    elif atr_percent > 1.4:
        regime="volatile"
    elif ranging:
        regime="ranging"
    else:
        regime="trending"
    trend_up=bool(e9.iloc[-1]>e21.iloc[-1]>e50.iloc[-1] and slope>0)
    trend_down=bool(e9.iloc[-1]<e21.iloc[-1]<e50.iloc[-1] and slope<0)
    vote=0
    if trend_up: vote+=2
    if trend_down: vote-=2
    vote += 1 if macd.iloc[-1]>macds.iloc[-1] else -1 if macd.iloc[-1]<macds.iloc[-1] else 0
    vote += 1 if 52<=rsi<=72 else -1 if 28<=rsi<=48 else 0
    vote += 1 if s.iloc[-1]>e9.iloc[-1] else -1 if s.iloc[-1]<e9.iloc[-1] else 0
    if regime in ("ranging","quiet"):
        signal="WAIT"
        reason="السوق متذبذب أو ضعيف الاتجاه؛ لا توجد إشارة واضحة"
    elif regime=="volatile" and abs(vote)<5:
        signal="WAIT"
        reason="تقلبات مرتفعة؛ الإشارة غير مستقرة"
    elif vote>=4:
        signal="CALL"
        reason="زخم صعودي مع توافق المتوسطات وMACD"
    elif vote<=-4:
        signal="PUT"
        reason="زخم هبوطي مع توافق المتوسطات وMACD"
    else:
        signal="WAIT"
        reason="تضارب بين الزخم والاتجاه؛ الأفضل المراقبة"
    strength=int(min(100,max(0,abs(vote)*16+(0 if ranging else 5))))
    base.update(signal=signal,direction={"CALL":"up","PUT":"down","WAIT":"flat"}[signal],
                score=abs(vote),strength=strength,regime=regime,
                trend="up" if trend_up else "down" if trend_down else "sideways",
                volatility="high" if volatility>.5 else "low" if volatility<.05 else "normal",
                reason=reason,
                indicators={"RSI":round(float(rsi),2),
                            "EMA9":round(float(e9.iloc[-1]),7),
                            "EMA21":round(float(e21.iloc[-1]),7),
                            "EMA50":round(float(e50.iloc[-1]),7),
                            "MACD":round(float(macd.iloc[-1]),8),
                            "ATR%":round(atr_percent,4),
                            "Volatility%":round(volatility,4)},
                samples=len(valid))
    base["next_candle"] = estimate_next_candle(valid, base)
    return base


def choose_best(options):
    usable=[x for x in options if x.get("indicators")]
    if not usable:
        return None
    # Avoid treating technical strength as a statistical win probability.
    return max(usable,key=lambda x:(
        1 if x.get("signal")!="WAIT" else 0,
        x.get("strength",0),
        x.get("score",0),
        -x.get("timeframe",60)))


def estimate_next_candle(rows, technical):
    """Directional *scenario* for the next candle, NOT a guaranteed forecast.
    
    Uses only completed OHLC candles, common reversal patterns, and ATR.
    No calibrated probabilities or price promises.
    """
    blank={"direction":"flat","pattern":"insufficient_data","scenario":"not_available",
           "expected_range_pct":None,"last_close":None,"evidence":[]}
    if len(rows)<30 or not technical.get("indicators"):
        return blank
    a,b=rows[-2],rows[-1]
    try:
        o,h,l,c=(float(b[k]) for k in ("open","high","low","close"))
        prev_o,prev_c=float(a["open"]),float(a["close"])
        body=abs(c-o)
        span=max(h-l,1e-12)
        upper=h-max(o,c)
        lower=min(o,c)-l
        pattern="no_clear_pattern"
        if body/span<.12:
            pattern="doji"
        elif lower>body*2.2 and upper<body*.7:
            pattern="hammer"
        elif upper>body*2.2 and lower<body*.7:
            pattern="shooting_star"
        elif c>o and prev_c<prev_o and o<=prev_c and c>=prev_o:
            pattern="bullish_engulfing"
        elif c<o and prev_c>prev_o and o>=prev_c and c<=prev_o:
            pattern="bearish_engulfing"
        elif c>o:
            pattern="bullish_body"
        else:
            pattern="bearish_body"
        score=0
        trend=technical.get("trend")
        if trend=="up": score+=2
        if trend=="down": score-=2
        score += 1 if c>o else -1 if c<o else 0
        score += 1 if pattern in ("hammer","bullish_engulfing") else -1 if pattern in ("shooting_star","bearish_engulfing") else 0
        if technical.get("regime") in ("quiet","ranging"):
            score=0
        direction="up" if score>=3 else "down" if score<=-3 else "flat"
        atr_pct=technical["indicators"].get("ATR%")
        return {"direction":direction,"pattern":pattern,
                "scenario":"bullish_continuation" if direction=="up" else
                           "bearish_continuation" if direction=="down" else "uncertain",
                "expected_range_pct":round(float(atr_pct),4) if atr_pct is not None else None,
                "last_close":c,
                "evidence":[technical.get("regime","unknown"),trend or "unknown",pattern]}
    except (ValueError,TypeError,KeyError,OverflowError):
        return blank


def stability_metric(technical):
    """Lower volatility in percent units means comparatively calmer market.
    This is NOT a trading signal or a win probability.
    """
    indicators=technical.get("indicators",{})
    if not indicators:
        return None
    atr=indicators.get("ATR%")
    vol=indicators.get("Volatility%")
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and x>=0 for x in (atr,vol)):
        return None
    return round(0.65*float(atr)+0.35*float(vol),6)
