"""24-hour prospective paper tournament. No broker order API."""
import asyncio
import json
import math
import os
import sqlite3
import time
from contextlib import contextmanager
import httpx

PROVIDERS={
 "Gemini":("GEMINI_API_KEY","GEMINI_MODEL","gemini-3.5-flash-lite","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
 "Groq":("GROQ_API_KEY","GROQ_MODEL","llama-3.3-70b-versatile","https://api.groq.com/openai/v1/chat/completions"),
 "Mistral":("MISTRAL_API_KEY","MISTRAL_MODEL","mistral-small-latest","https://api.mistral.ai/v1/chat/completions"),
 "Cloudflare":("CLOUDFLARE_API_TOKEN","CLOUDFLARE_MODEL","@cf/meta/llama-3.1-8b-instruct","https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"),
 "OpenRouter":("OPENROUTER_API_KEY","OPENROUTER_MODEL","openrouter/free","https://openrouter.ai/api/v1/chat/completions"),
}
NAMES=(*PROVIDERS,"ROZ KING")
STAKE=10
INITIAL=1000
def interval():
    return max(60,min(86400,int(os.getenv("DEMO_INTERVAL_SECONDS","3600"))))
def limit():
    return max(1,min(1440,int(os.getenv("DEMO_MAX_ROUNDS","24"))))
def config(name):
    key,var,default,url=PROVIDERS[name]
    return bool(os.getenv(key,"").strip() and (name!="Cloudflare" or os.getenv("CLOUDFLARE_ACCOUNT_ID","").strip()))
def model(name):
    if name=="ROZ KING":return "3-of-5 consensus"
    _,var,default,_=PROVIDERS[name]
    return os.getenv(var,default)
def candles(rows,now):
    clean={}
    for r in rows:
        try:
            t=int(r["time"]);o,h,l,c=[float(r[k]) for k in ("open","high","low","close")]
            if t%60 or t+60>now or not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:continue
            clean[t]={"time":t,"open":o,"high":h,"low":l,"close":c}
        except (TypeError,ValueError,KeyError,OverflowError):continue
    return [clean[t] for t in sorted(clean)]
def outcome(direction,o,c,payout):
    if o==c:return "TIE",0.0
    if (c>o)==(direction=="UP"):return "WIN",round(STAKE*payout/100,2)
    return "LOSS",-float(STAKE)
def consensus(votes):
    for d in ("UP","DOWN"):
        if votes.count(d)>=3:return d
    return "WAIT"
class Tournament:
    def __init__(self, path=None):
        self.path=path or os.getenv("DEMO_DB_PATH","/tmp/eo-demo-tournament.sqlite3")
        self.status="idle"
        self.coverage={"at":0,"total":0,"fresh":0}
        self.candidate=None
    @contextmanager
    def db(self):
        con=sqlite3.connect(self.path,timeout=3)
        con.row_factory=sqlite3.Row
        try:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS demo_runs(id INTEGER PRIMARY KEY,asset INTEGER NOT NULL,name TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,state TEXT NOT NULL,next_at INTEGER NOT NULL,rounds INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS demo_observations(run INTEGER,round INTEGER,bot TEXT,model TEXT,target INTEGER,created INTEGER,direction TEXT,payout REAL,result TEXT,pnl REAL DEFAULT 0,entry REAL,exit REAL,note TEXT,PRIMARY KEY(run,round,bot));
            """)
            fields={r[1] for r in con.execute("PRAGMA table_info(demo_observations)")}
            if "asset" not in fields:con.execute("ALTER TABLE demo_observations ADD COLUMN asset INTEGER")
            if "market_name" not in fields:con.execute("ALTER TABLE demo_observations ADD COLUMN market_name TEXT")
            con.commit()
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:con.close()
    def current(self,con):
        return con.execute("SELECT * FROM demo_runs ORDER BY id DESC LIMIT 1").fetchone()
    def start(self,asset,now=None):
        if os.getenv("DEMO_ONLY","true").lower()!="true":raise ValueError("DEMO_ONLY must be true")
        if not any(config(n) for n in PROVIDERS):raise ValueError("No AI providers configured")
        now=int(time.time() if now is None else now)
        with self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            r=self.current(con)
            if r and r["state"] in ("RUNNING","SETTLING"):raise ValueError("Tournament already running")
            con.execute("INSERT INTO demo_runs(asset,name,start,end,state,next_at) VALUES(?,?,?,?,?,?)",(int(asset["id"]),str(asset["name"]),now,now+86400,"RUNNING",now))
        return self.summary()
    def stop(self):
        with self.db() as con:
            r=self.current(con)
            if r and r["state"]=="RUNNING":
                con.execute("UPDATE demo_runs SET state='SETTLING',end=? WHERE id=?",(int(time.time()),r["id"]))
        return self.summary()
    def summary(self):
        with self.db() as con:
            r=self.current(con)
            info=dict(r) if r else None
            rows=[dict(x) for x in con.execute("SELECT * FROM demo_observations WHERE run=? ORDER BY round DESC,bot",(r["id"],))] if r else []
        bots=[]
        for n in NAMES:
            obs=[x for x in rows if x["bot"]==n]
            counts={k:sum(x["result"]==k for x in obs) for k in ("WIN","LOSS","TIE","WAIT","ERROR","MISSING","PENDING")}
            resolved=counts["WIN"]+counts["LOSS"]+counts["TIE"]
            profit=round(sum(x["pnl"] for x in obs),2)
            bots.append(dict(name=n,model=(obs[0]["model"] if obs else model(n)),configured=(config(n) if n in PROVIDERS else True),counts=counts,resolved=resolved,pnl=profit,balance=round(INITIAL+profit,2),win_rate=round(100*counts["WIN"]/(counts["WIN"]+counts["LOSS"]),1) if counts["WIN"]+counts["LOSS"] else None))
        bots.sort(key=lambda b:(-b["pnl"],-b["resolved"],b["name"]))
        eligible=[b for b in bots if b["resolved"]]
        winners=[b["name"] for b in eligible if b["pnl"]==eligible[0]["pnl"]] if eligible else []
        return {"run":info,"bots":bots,"leaders":winners,"status":self.status,"interval":interval(),"max_rounds":limit(),"now":int(time.time()),"trades":rows[:120],"demo_only":True,"coverage":self.coverage,"candidate":self.candidate}
    def settle(self,run,rows,now,asset_id=None):
        asset_id=run["asset"] if asset_id is None else asset_id
        prices={r["time"]:r for r in rows}
        with self.db() as con:
            for r in con.execute("SELECT * FROM demo_observations WHERE run=? AND result='PENDING' AND COALESCE(asset,?)=?",(run["id"],run["asset"],asset_id)).fetchall():
                bar=prices.get(r["target"])
                if bar and r["target"]+60<=now:
                    result,pnl=outcome(r["direction"],bar["open"],bar["close"],r["payout"])
                    con.execute("UPDATE demo_observations SET result=?,pnl=?,entry=?,exit=? WHERE run=? AND round=? AND bot=?",(result,pnl,bar["open"],bar["close"],run["id"],r["round"],r["bot"]))
                elif now>max(r["target"]+180,min(run["end"]+300,r["target"]+3600)):
                    con.execute("UPDATE demo_observations SET result='MISSING',note='No completed target candle received' WHERE run=? AND round=? AND bot=?",(run["id"],r["round"],r["bot"]))
            if now>=run["end"]:
                pending=con.execute("SELECT COUNT(*) FROM demo_observations WHERE run=? AND result='PENDING'",(run["id"],)).fetchone()[0]
                con.execute("UPDATE demo_runs SET state=? WHERE id=?",("SETTLING" if pending else "FINISHED",run["id"]))
    async def predict(self,name,data):
        key,var,default,url=PROVIDERS[name];m=model(name)
        if not config(name):return ("ERROR","missing API configuration",m)
        url=url.format(account=os.getenv("CLOUDFLARE_ACCOUNT_ID",""))
        prompt=("For a virtual research competition only, classify the direction of the future complete 60-second candle at the specified UTC target timestamp. Use the supplied completed OHLC and technical measurements only. Reply exactly UP, DOWN, or WAIT when uncertain. No real order is placed. Data: "+json.dumps(data,allow_nan=False))
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                res=await client.post(url,headers={"Authorization":"Bearer "+os.environ[key]},json={"model":m,"messages":[{"role":"user","content":prompt}],"max_tokens":32})
            if res.status_code!=200:return ("ERROR","HTTP "+str(res.status_code),m)
            body=res.json()
            ans=body["choices"][0]["message"]["content"].strip().upper()
            m=str(body.get("model") or m)[:200]
            if ans not in ("UP","DOWN","WAIT"):return ("ERROR","invalid model response",m)
            return (ans,"",m)
        except Exception as e:return ("ERROR",type(e).__name__,m)
    async def tick(self,market,analyze,scan=None):
        with self.db() as con:
            raw=self.current(con)
            run=dict(raw) if raw else None
            pending_ids=[r[0] for r in con.execute("SELECT DISTINCT COALESCE(asset,?) FROM demo_observations WHERE run=? AND result='PENDING'",(run["asset"],run["id"]))] if run else []
        snapshot=scan.snapshot if scan is not None else {"at":0,"total":0,"fresh":0,"markets":[]}
        self.coverage={k:snapshot.get(k,0) for k in ("at","total","fresh")}
        if not run or run["state"]=="FINISHED":self.status="idle";return
        now=int(time.time())
        # Each simulated observation is evaluated only with its own market data.
        for aid in pending_ids or [run["asset"]]:
            cached=market.cache.get((aid,60))
            self.settle(run,candles(cached[1],now) if cached else [],now,aid)
        if run["state"]!="RUNNING" or now>=run["end"]:self.status="settling";return
        if market.status!="connected":self.status="waiting for EO data";return
        active={a["id"]:a for a in market.assets if a["active"]}
        choices=[]
        for row in snapshot.get("markets",[]):
            aid=row["id"]
            if row["status"]!="fresh" or aid not in active or (run["asset"]>=0 and aid!=run["asset"]):continue
            if now-row.get("last_candle",0)>150:continue
            try:payout=float(active[aid].get("profit",0))
            except (ValueError,TypeError):continue
            if not math.isfinite(payout) or not 0<payout<=100:continue
            if row.get("agreement",0)<2 or row.get("regime") in ("quiet","volatile"):continue
            choices.append((row["agreement"],row.get("last_candle",0),aid,row))
        self.candidate=None
        if not choices:self.status="waiting for fresh research candidates";return
        _,_,aid,choice=max(choices,key=lambda item:(item[0],item[1],-item[2]))
        self.candidate={"id":aid,"name":choice["name"],"agreement":choice["agreement"],"strategies":choice["strategies"]}
        if run["rounds"]>=limit():self.status="AI round limit reached; market scan continues";return
        if now<run["next_at"]:self.status="market scan active; waiting for next AI round";return
        cached=market.cache.get((aid,60))
        rows=candles(cached[1],now) if cached else []
        if len(rows)<55 or now-rows[-1]["time"]>150 or any(b["time"]-a["time"]!=60 for a,b in zip(rows[-55:-1],rows[-54:])):
            self.status="waiting for fresh contiguous candles";return
        payout=float(active[aid]["profit"])
        target=((now+30)//60+1)*60
        if target+60>run["end"]:self.status="last round window closed";return
        technical=await asyncio.to_thread(analyze,rows,now=now,timeframe=60)
        metrics={k:float(v) for k,v in technical.get("indicators",{}).items() if isinstance(v,(float,int)) and math.isfinite(v)}
        data={"asset":choice["name"],"target_utc":target,"candles":rows[-30:],"indicators":metrics,"trend":technical.get("trend"),"regime":technical.get("regime"),"strategy_votes":choice["strategies"]}
        with self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            fresh=self.current(con)
            if fresh["id"]!=run["id"] or fresh["state"]!="RUNNING" or fresh["next_at"]>now:return
            round_no=fresh["rounds"]+1
            con.execute("UPDATE demo_runs SET rounds=?,next_at=? WHERE id=?",(round_no,now+interval(),run["id"]))
            for name in NAMES:
                con.execute("INSERT INTO demo_observations(run,round,bot,model,target,created,direction,payout,result,note,asset,market_name) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(run["id"],round_no,name,model(name),target,now,"WAIT",payout,"ERROR","interrupted or awaiting model",aid,choice["name"]))
        self.status="asking five models"
        results=await asyncio.gather(*(self.predict(n,data) for n in PROVIDERS))
        results.append((consensus([v[0] for v in results]),"","3-of-5 consensus"))
        stamp=int(time.time())
        with self.db() as con:
            fresh=self.current(con)
            if fresh["id"]!=run["id"] or fresh["state"]!="RUNNING":return
            for name,(direction,note,m) in zip(NAMES,results):
                if stamp>=target:direction,note="ERROR","response arrived after target began"
                if direction in ("UP","DOWN"):
                    balance=INITIAL+con.execute("SELECT COALESCE(SUM(pnl),0) FROM demo_observations WHERE run=? AND bot=?",(run["id"],name)).fetchone()[0]
                    held=STAKE*con.execute("SELECT COUNT(*) FROM demo_observations WHERE run=? AND bot=? AND result='PENDING'",(run["id"],name)).fetchone()[0]
                    if balance-held<STAKE:direction,note="WAIT","insufficient virtual balance"
                result="PENDING" if direction in ("UP","DOWN") else direction
                con.execute("UPDATE demo_observations SET model=?,created=?,direction=?,result=?,note=? WHERE run=? AND round=? AND bot=?",(m,stamp,direction,result,note,run["id"],round_no,name))
        self.status="round recorded"
    async def worker(self,market,analyze,scan=None):
        while True:
            try:await self.tick(market,analyze,scan)
            except asyncio.CancelledError:raise
            except Exception as exc:self.status="error: "+type(exc).__name__
            await asyncio.sleep(15)
