"""Short chart intervals; aggregate ONLY complete aligned real candles."""
import math

def aggregate(rows,source,target,now):
    if target<source or target%source:raise ValueError("Invalid interval")
    groups={}
    for r in rows:
        try:
            stamp=int(r["time"])
            vals=[float(r[k]) for k in ("open","high","low","close")]
            if stamp%source or stamp+source>now or not all(math.isfinite(v) for v in vals):continue
            o,h,l,c=vals
            if not l<=min(o,c)<=max(o,c)<=h:continue
            bucket=stamp//target*target
            groups.setdefault(bucket,{})[stamp]=dict(time=stamp,open=o,high=h,low=l,close=c)
        except (TypeError,ValueError,KeyError,OverflowError):continue
    out=[]
    for t,parts in sorted(groups.items()):
        required=list(range(t,t+target,source))
        if t+target>now or any(k not in parts for k in required):continue
        bars=[parts[k] for k in required]
        out.append(dict(time=t,open=bars[0]["open"],high=max(b["high"] for b in bars),
                        low=min(b["low"] for b in bars),close=bars[-1]["close"]))
    return out

def parse_selection(raw,available):
    import json
    data=json.loads(raw.strip().removeprefix('```json').removesuffix('```').strip())
    if not isinstance(data,dict) or type(data.get("frame")) is not int or data["frame"] not in available:
        raise ValueError("AI did not choose an available frame")
    summary=data.get("summary")
    if not isinstance(summary,str) or not summary.strip():raise ValueError("Missing explanation")
    return data["frame"],summary.strip()[:2500]
