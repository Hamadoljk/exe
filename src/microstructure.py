"""Bounded, descriptive candle microstructure analysis."""
import math
import time
import statistics

def candle_report(rows, frame, now=None):
    now=time.time() if now is None else now
    valid={}
    for r in rows[-500:]:
        try:
            t=int(r["time"])
            o,h,l,c=(float(r[k]) for k in ("open","high","low","close"))
            if t%frame or t>now or not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
                continue
            valid[t]=(o,h,l,c)
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
    closed=[(t,*v) for t,v in sorted(valid.items()) if t+frame<=now]
    tail=[]
    for row in reversed(closed):
        if tail and tail[-1][0]-row[0]!=frame:break
        tail.append(row)
    tail.reverse()
    if len(tail)<20 or now-tail[-1][0]>3*frame:
        return {"status":"insufficient","samples":len(tail),"frame":frame}
    recent=tail[-20:]
    moves=[math.log(b[4]/a[4]) for a,b in zip(recent,recent[1:])]
    ranges=[(h-l)/c*100 for _,o,h,l,c in recent]
    distance=sum(abs(x) for x in moves)
    efficiency=abs(sum(moves))/distance if distance else 0
    direction="up" if sum(moves)>0 else "down" if sum(moves)<0 else "flat"
    regime="ranging" if efficiency<.25 else "directional" if efficiency>.55 else "mixed"
    bars=[]
    for t,o,h,l,c in tail[-8:]:
        span=h-l
        body=abs(c-o)
        bars.append({"time":t,"direction":"up" if c>o else "down" if c<o else "flat",
                     "body_pct":round(body/span*100,2) if span else 0,
                     "upper_wick_pct":round((h-max(o,c))/span*100,2) if span else 0,
                     "lower_wick_pct":round((min(o,c)-l)/span*100,2) if span else 0,
                     "pattern":"doji" if not span or body/span<.1 else "long_body" if body/span>.7 else "mixed"})
    return {"status":"available","frame":frame,"samples":len(tail),"last_closed":tail[-1][0]+frame,
            "direction":direction,"regime":regime,"efficiency":round(efficiency,3),
            "volatility_pct":round(statistics.stdev(moves)*100,6),"median_range_pct":round(statistics.median(ranges),6),
            "support":min(r[3] for r in recent),"resistance":max(r[2] for r in recent),"bars":bars}
