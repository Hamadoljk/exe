"""Q8 ROZ AI Empire — read-only EO data, paper simulations only."""
import asyncio, contextlib, hmac, json, math, os, sqlite3, time
from datetime import datetime, timezone
from pathlib import Path
import httpx
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from src.market import Market

if os.getenv("DEMO_ONLY","true").lower() != "true":
    raise RuntimeError("Only DEMO_ONLY=true is supported")
if os.getenv("EO_BROKER_TOKEN"):
    os.environ["EXPERT_OPTION_TOKEN"]=os.environ["EO_BROKER_TOKEN"]
market=Market()
BOTS=("Gemini","Groq","Mistral","Cloudflare","OpenRouter","ROZ KING")
providers={
 "Gemini":("GEMINI_API_KEY","GEMINI_MODEL","gemini-2.5-flash-lite","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
 "Groq":("GROQ_API_KEY","GROQ_MODEL","llama-3.3-70b-versatile","https://api.groq.com/openai/v1/chat/completions"),
 "Mistral":("MISTRAL_API_KEY","MISTRAL_MODEL","mistral-small-latest","https://api.mistral.ai/v1/chat/completions"),
 "Cloudflare":("CLOUDFLARE_API_TOKEN","CLOUDFLARE_MODEL","@cf/meta/llama-3.1-8b-instruct","https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"),
 "OpenRouter":("OPENROUTER_API_KEY","OPENROUTER_MODEL","openrouter/free","https://openrouter.ai/api/v1/chat/completions"),
}
INTERVAL=max(300,int(os.getenv("AI_INTERVAL_SECONDS","3600")))
LIMIT=max(1,min(48,int(os.getenv("AI_DAILY_LIMIT","24"))))
DB_PATH=os.getenv("EMPIRE_DB_PATH","/tmp/q8-empire.sqlite3")
db=sqlite3.connect(DB_PATH)
db.row_factory=sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS bots(name TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS calls(day TEXT, bot TEXT, count INTEGER, PRIMARY KEY(day,bot));
CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY, bot TEXT, asset INTEGER, name TEXT, created INTEGER, target INTEGER, direction TEXT, payout REAL, result TEXT DEFAULT 'PENDING', pnl REAL DEFAULT 0, UNIQUE(bot,asset,target));
""")
db.executemany("INSERT OR IGNORE INTO bots(name) VALUES(?)",[(b,) for b in BOTS]);db.commit()
state={"status":"starting","asset":None,"candles":[],"last_cycle":None,"next_cycle":None,"providers":{}}
def enabled():
    return {r["name"]:bool(r["enabled"]) for r in db.execute("SELECT * FROM bots")}
def configured(bot):
    return bool(os.getenv(providers[bot][0]) and (bot!="Cloudflare" or os.getenv("CLOUDFLARE_ACCOUNT_ID")))
def budget(bot):
    day=datetime.now(timezone.utc).date().isoformat()
    row=db.execute("SELECT count FROM calls WHERE day=? AND bot=?",(day,bot)).fetchone()
    if row and row[0]>=LIMIT:return False
    db.execute("INSERT INTO calls VALUES(?,?,1) ON CONFLICT(day,bot) DO UPDATE SET count=count+1",(day,bot));db.commit()
    return True
def closed_candles(rows,now):
    clean={}
    for r in rows:
        try:
            t=int(r["time"]); o,h,l,c=(float(r[k]) for k in ("open","high","low","close"))
            if t%60 or t+60>now or not all(math.isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:continue
            clean[t]={"time":t,"open":o,"high":h,"low":l,"close":c}
        except (KeyError,ValueError,TypeError):continue
    return [clean[t] for t in sorted(clean)]
def settle(asset,rows,now):
    bytime={r["time"]:r for r in rows}
    for r in db.execute("SELECT * FROM observations WHERE asset=? AND result='PENDING'",(asset,)).fetchall():
        candle=bytime.get(r["target"])
        if candle:
            o,c=candle["open"],candle["close"]
            result="TIE" if o==c else "WIN" if (c>o)==(r["direction"]=="UP") else "LOSS"
            pnl=r["payout"]*10 if result=="WIN" else -10 if result=="LOSS" else 0
        elif now>r["target"]+3600:result,pnl="MISSING",0
        else:continue
        db.execute("UPDATE observations SET result=?,pnl=? WHERE id=?",(result,pnl,r["id"]))
    db.commit()
def record(bot,asset,target,direction,now):
    if direction not in ("UP","DOWN") or now>=target or not enabled().get(bot):return
    payout=float(asset.get("profit",0))
    if not math.isfinite(payout) or not 0<payout<=100:return
    bal=1000+db.execute("SELECT COALESCE(SUM(pnl),0) FROM observations WHERE bot=?",(bot,)).fetchone()[0]
    pending=db.execute("SELECT COUNT(*) FROM observations WHERE bot=? AND result='PENDING'",(bot,)).fetchone()[0]
    if bal-10*pending<10:return
    db.execute("INSERT OR IGNORE INTO observations(bot,asset,name,created,target,direction,payout) VALUES(?,?,?,?,?,?,?)",(bot,asset["id"],asset["name"],now,target,direction,payout/100));db.commit()
async def predict(bot,rows):
    key,modelvar,default,url=providers[bot]
    if not configured(bot):state["providers"][bot]="missing key";return "WAIT"
    if not budget(bot):state["providers"][bot]="daily limit";return "WAIT"
    model=os.getenv(modelvar,default)
    url=url.format(account=os.getenv("CLOUDFLARE_ACCOUNT_ID",""))
    data=[[r[k] for k in ("open","high","low","close")] for r in rows[-30:]]
    prompt="Research simulation only. Forecast direction of a full 60-second candle beginning 30–90 seconds after this request from historical closed OHLC; uncertainty is high. Reply exactly UP, DOWN, or WAIT if unsure. OHLC: "+json.dumps(data)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            res=await client.post(url,headers={"Authorization":"Bearer "+os.environ[key]},json={"model":model,"messages":[{"role":"user","content":prompt}],"max_tokens":12})
        if res.status_code!=200:
            state["providers"][bot]="HTTP "+str(res.status_code);return "WAIT"
        answer=res.json()["choices"][0]["message"]["content"].strip().upper()
        if answer not in ("UP","DOWN","WAIT"):
            state["providers"][bot]="invalid response";return "WAIT"
        state["providers"][bot]="OK: "+answer
        return answer
    except Exception as exc:
        state["providers"][bot]=type(exc).__name__;return "WAIT"
async def loop():
    next_call=0
    while True:
        try:
            await market.refresh()
            state["status"]=market.status
            active=[a for a in market.assets if a["active"] and a["profit"]>0]
            wanted=os.getenv("EO_ASSET_ID","")
            asset=next((a for a in active if str(a["id"])==wanted),None) if wanted else (active[0] if active else None)
            if asset:
                state["asset"]=asset
                market.watched_asset=asset["id"]
                rows=closed_candles(await market.candles(asset["id"],60),time.time())
                state["candles"]=rows[-80:]
                now=int(time.time());settle(asset["id"],rows,now)
                # Missing outcomes are not counted as losses or fabricated.
                db.execute("UPDATE observations SET result='MISSING' WHERE result='PENDING' AND target<?",(now-3600,));db.commit()
                flags=enabled()
                if now>=next_call and any(flags.values()) and len(rows)>=30 and now-rows[-1]["time"]<=150:
                    # Next full candle starts at least 30 seconds after decision begins.
                    target=((now+30)//60+1)*60
                    selected=[b for b in providers if flags[b] or flags["ROZ KING"]]
                    votes=await asyncio.gather(*(predict(b,rows) for b in selected))
                    stamp=int(time.time())
                    for b,v in zip(selected,votes):record(b,asset,target,v,stamp)
                    up,down=votes.count("UP"),votes.count("DOWN")
                    if up>=3 or down>=3:record("ROZ KING",asset,target,"UP" if up>=3 else "DOWN",stamp)
                    next_call=stamp+INTERVAL;state.update(last_cycle=stamp,next_cycle=next_call)
            else:
                state["asset"]=None;state["candles"]=[]
        except asyncio.CancelledError:raise
        except Exception as exc:state["status"]="error: "+type(exc).__name__
        await asyncio.sleep(15)
@contextlib.asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(loop())
    try:yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):await task
        await market.close()
app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
def auth(request:Request):
    password=os.getenv("EMPIRE_PASSWORD","")
    if len(password)<12 or not hmac.compare_digest(request.headers.get("authorization","").encode(),("Bearer "+password).encode()):
        raise HTTPException(401,"Invalid password or server not configured")
@app.get("/health")
def health():return {"ok":True,"demo_only":True}
@app.get("/")
def home():return FileResponse(Path(__file__).with_name("empire.html"),headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"})
@app.get("/empire/status",dependencies=[Depends(auth)])
async def status():
    flags=enabled();bots=[]
    for b in BOTS:
        counts={r[0]:r[1] for r in db.execute("SELECT result,COUNT(*) FROM observations WHERE bot=? GROUP BY result",(b,))}
        pnl=db.execute("SELECT COALESCE(SUM(pnl),0) FROM observations WHERE bot=?",(b,)).fetchone()[0]
        bots.append({"name":b,"enabled":flags[b],"configured":configured(b) if b in providers else True,"provider":state["providers"].get(b,"waiting"),"balance":round(1000+pnl,2),"pnl":round(pnl,2),"counts":counts})
    trades=[dict(r) for r in db.execute("SELECT * FROM observations ORDER BY id DESC LIMIT 100")]
    return {**state,"bots":bots,"trades":trades,"daily_limit":LIMIT,"interval":INTERVAL,"demo_only":True}
class Toggle(BaseModel):
    enabled:bool
@app.post("/empire/bots/{name}",dependencies=[Depends(auth)])
async def toggle(name:str,value:Toggle):
    if name not in (*BOTS,"all"):raise HTTPException(404,"Unknown bot")
    if name=="all":db.execute("UPDATE bots SET enabled=?",(int(value.enabled),))
    else:db.execute("UPDATE bots SET enabled=? WHERE name=?",(int(value.enabled),name))
    db.commit();return {"ok":True}
