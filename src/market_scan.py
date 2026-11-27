"""Descriptive research metrics for all broker-listed markets.
Scores measure agreement of unvalidated heuristics, not a win probability.
"""
import asyncio
import math
import time
from src.demo_tournament import candles

def direction(x,epsilon=0):
    return "UP" if x>epsilon else "DOWN" if x<-epsilon else "WAIT"

def measures(rows,technical):
    closes=[r["close"] for r in rows]
    ind=technical.get("indicators",{})
    if len(closes)<55 or not ind:return {}
    last=closes[-1]
    sma=sum(closes[-20:])/20
    sd=math.sqrt(sum((v-sma)**2 for v in closes[-20:])/20)
    ema=direction(ind["EMA9"]-ind["EMA21"]) if (ind["EMA9"]>ind["EMA21"]>ind["EMA50"] or ind["EMA9"]<ind["EMA21"]<ind["EMA50"]) else "WAIT"
    rsi=ind["RSI"]
    # Independent descriptive momentum and mean-reversion heuristics.
    return {
        "EMA trend":ema,
        "MACD":direction(ind["MACD"]),
        "RSI momentum":"UP" if 52<=rsi<=72 else "DOWN" if 28<=rsi<=48 else "WAIT",
        "Bollinger reversion":"DOWN" if sd and last>sma+2*sd else "UP" if sd and last<sma-2*sd else "WAIT",
        "Momentum":direction(last-closes[-6],last*0.00001),
        "Range breakout":"UP" if last>max(r["high"] for r in rows[-21:-1]) else "DOWN" if last<min(r["low"] for r in rows[-21:-1]) else "WAIT",
        "Candle pattern":{"up":"UP","down":"DOWN"}.get(technical.get("next_candle",{}).get("direction"),"WAIT"),
    }

def scan_snapshot(assets,cache,analyze,now):
    output=[]
    for a in assets:
        if not a.get("active"):continue
        entry=cache.get((a["id"],60))
        rows=candles(entry[1],now) if entry else []
        row={"id":a["id"],"name":a["name"],"payout":a.get("profit"),"status":"waiting","strategies":{},"agreement":0}
        if rows:row["last_candle"]=rows[-1]["time"]
        if len(rows)>=55 and now-rows[-1]["time"]<=150 and all(b["time"]-x["time"]==60 for x,b in zip(rows[-55:-1],rows[-54:])):
            try:
                technical=analyze(rows,now=now,timeframe=60)
                votes=measures(rows,technical)
                if votes:
                    counts=list(votes.values());up=counts.count("UP");down=counts.count("DOWN")
                    row.update(status="fresh",strategies=votes,agreement=abs(up-down),up=up,down=down,
                               trend=technical.get("trend"),regime=technical.get("regime"),
                               indicators=technical.get("indicators",{}),
                               pattern=technical.get("next_candle",{}).get("pattern"),
                               last_close=rows[-1]["close"])
            except (ValueError,TypeError,KeyError,OverflowError):pass
        output.append(row)
    return {"at":int(now),"total":len(output),"fresh":sum(r["status"]=="fresh" for r in output),
            "first16":output[:16],"markets":output}

class MarketScan:
    def __init__(self):
        self.snapshot={"at":0,"total":0,"fresh":0,"first16":[],"markets":[]}
    async def worker(self,market,analyze):
        while True:
            try:
                if market.status=="connected":
                    assets=[dict(a) for a in market.assets]
                    cache={k:(v[0],list(v[1])) for k,v in market.cache.items() if k[1]==60}
                    self.snapshot=await asyncio.to_thread(scan_snapshot,assets,cache,analyze,time.time())
                else:self.snapshot={"at":int(time.time()),"total":0,"fresh":0,"first16":[],"markets":[]}
            except asyncio.CancelledError:raise
            except Exception:pass
            await asyncio.sleep(60)
