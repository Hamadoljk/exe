"""EO market dashboard API. Read-only scans; no order routes."""
import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from src.ai import AIUnavailable, choose_frame, configured_providers, explain
from src.market import Market, PREFERRED
from src.signals import analyze, choose_best

market=Market()
log=logging.getLogger("uvicorn.error")
results={}
frame_cache={}
ai_cache={}
scan_errors={}
login_attempts={}
priority=asyncio.Queue(maxsize=300)
scan_lock=asyncio.Lock()
scan_state={"asset":None,"timeframe":None,"last_scan":0}
FRAMES=(60,300,900)


def cookie_value():
    password=os.getenv("DASHBOARD_PASSWORD","")
    return hmac.new(password.encode(),b"EO-dashboard-v2",hashlib.sha256).hexdigest()

def auth(request:Request):
    password=os.getenv("DASHBOARD_PASSWORD","")
    if not password or not secrets.compare_digest(request.cookies.get("eo_session",""),cookie_value()):
        raise HTTPException(401,"Login required")

def known(asset_id):
    return next((x for x in market.assets if x["id"]==asset_id),None)

def public_result(asset_id):
    value=results.get(asset_id)
    if not value:
        return {"signal":"WAIT","direction":"flat","reason":"بانتظار وصول بيانات الشموع",
                "candles":[],"indicators":{},"timeframe":None,"regime":"unknown",
                "trend":"unknown","volatility":"unknown","strength":0,"frames":[],"ai":None}
    # Technical result remains visible, but mark it stale rather than make a
    # false live claim when the market feed is down or candles expire.
    age=time.time()-value["at"]
    result=dict(value)
    result["stale"]=age>max(240,value.get("timeframe",60)*3)
    if result["stale"]:
        result["signal"]="WAIT"
        result["direction"]="flat"
        result["reason"]="التحليل قديم؛ بانتظار بيانات جديدة من السوق"
    return result

async def update_one(asset_id,frame):
    a=known(asset_id)
    if not a or not a["active"]:
        return
    async with scan_lock:
        scan_state.update(asset=asset_id,timeframe=frame)
        rows=await market.candles(asset_id,frame)
        analysis=analyze(rows,timeframe=frame)
        cache=frame_cache.setdefault(asset_id,{})
        cache[frame]={"analysis":analysis,"candles":rows,"at":time.time()}
        opts=[v["analysis"] for v in cache.values()]
        best=choose_best(opts)
        if best:
            item=cache[best["timeframe"]]
            results[asset_id]={**best,"asset":a,"at":item["at"],
                "candles":item["candles"],"frames":[{
                    "timeframe":x["timeframe"],"signal":x["signal"],
                    "strength":x["strength"],"regime":x["regime"],
                    "trend":x["trend"]} for x in opts],
                "ai":ai_cache.get(asset_id,{}).get("report")}
            scan_errors.pop(asset_id,None)
            scan_state["last_scan"]=time.time()
            if len(results) in (1, 5, 10, 20, 40, 60, 80, 100, 120):
                log.info("EO scan progress: completed_assets=%d total_active=%d tf=%d last_candle_count=%d",len(results),sum(a["active"] for a in market.assets),frame,len(rows))

async def maintain():
    while True:
        await market.refresh()
        await asyncio.sleep(35)

async def scanner():
    # Give all available assets a 1m scan quickly; then 5m and 15m,
    # periodically cycling rather than processing a single asset forever.
    while True:
        if market.status!="connected":
            await asyncio.sleep(3)
            continue
        snapshot=[a["id"] for a in list(market.assets) if a["active"]]
        if not snapshot:
            await asyncio.sleep(6)
            continue
        for frame in FRAMES:
            for asset_id in snapshot:
                if market.status!="connected":
                    break
                tasks=[(asset_id,frame)]
                try:
                    request=priority.get_nowait()
                    if request not in tasks:
                        tasks.insert(0,request)
                    priority.task_done()
                except asyncio.QueueEmpty:
                    pass
                for a,tf in tasks:
                    try:
                        await update_one(a,tf)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        scan_errors[a]=type(exc).__name__
                        # Avoid including remote response/token in logs.
                        log.warning("EO candle request failed: asset=%s tf=%s type=%s",a,tf,type(exc).__name__)
                await asyncio.sleep(.25)
            log.info("EO timeframe pass complete: frame=%d observed_assets=%d active_assets=%d",frame,sum(frame in frame_cache.get(x,{}) for x in snapshot),len(snapshot))
        await asyncio.sleep(12)

@asynccontextmanager
async def lifespan(app):
    t1=asyncio.create_task(maintain())
    t2=asyncio.create_task(scanner())
    yield
    for t in (t1,t2):t.cancel()
    for t in (t1,t2):
        with suppress(asyncio.CancelledError):await t
    await market.close()

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)


@app.get("/health")
def health():
    return {"ok":True}

@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"),headers={"Cache-Control":"no-store"})

@app.post("/login")
async def login(request:Request):
    ip=request.client.host if request.client else "unknown"
    now=time.monotonic()
    attempts=[t for t in login_attempts.get(ip,[]) if now-t<60]
    if len(attempts)>=7:
        raise HTTPException(429,"Try again later")
    login_attempts[ip]=attempts+[now]
    body=await request.json()
    password=os.getenv("DASHBOARD_PASSWORD","")
    entered=body.get("password","")
    if not password or not isinstance(entered,str) or not secrets.compare_digest(entered.encode(),password.encode()):
        raise HTTPException(401,"Incorrect password")
    login_attempts.pop(ip,None)
    response=JSONResponse({"ok":True})
    response.set_cookie("eo_session",cookie_value(),httponly=True,secure=True,samesite="strict",max_age=86400)
    return response

@app.post("/logout",dependencies=[Depends(auth)])
def logout():
    response=JSONResponse({"ok":True})
    response.delete_cookie("eo_session",httponly=True,secure=True,samesite="strict")
    return response

@app.get("/api/status",dependencies=[Depends(auth)])
def status():
    total=sum(a["active"] for a in market.assets)
    scanned=sum(a["id"] in results for a in market.assets if a["active"])
    return {"status":market.status,"error_code":market.error_code,
            "last_connected":market.last_connected,"last_attempt":market.last_attempt,
            "total":total,"scanned":scanned,"scanning":dict(scan_state),
            "ai_enabled":os.getenv("AI_ANALYSIS_ENABLED","0")=="1",
            "ai_available":configured_providers()}

@app.get("/api/assets",dependencies=[Depends(auth)])
def assets():
    return [dict(a,
                 signal=public_result(a["id"]).get("signal","WAIT"),
                 strength=public_result(a["id"]).get("strength",0),
                 regime=public_result(a["id"]).get("regime","unknown"),
                 timeframe=public_result(a["id"]).get("timeframe"),
                 spark=[r["close"] for r in public_result(a["id"]).get("candles",[])[-24:]])
            for a in market.assets]

@app.get("/api/desired",dependencies=[Depends(auth)])
def desired():
    present=[x["name"] for x in market.assets]
    return {"requested_market_names":PREFERRED,"available_assets":present,
            "source":"Expert Option token; no fabricated markets"}

@app.get("/api/analysis/{asset_id}",dependencies=[Depends(auth)])
def analysis(asset_id:int):
    if known(asset_id) is None:
        raise HTTPException(404,"Asset not listed by broker")
    return public_result(asset_id)

@app.post("/api/scan/{asset_id}",dependencies=[Depends(auth)])
async def enqueue(asset_id:int):
    if not known(asset_id):
        raise HTTPException(404,"Asset not listed by broker")
    for frame in FRAMES:
        if priority.full():
            break
        priority.put_nowait((asset_id,frame))
    return {"queued":True}

@app.post("/api/ai/{asset_id}",dependencies=[Depends(auth)])
async def ai_review(asset_id:int):
    asset=known(asset_id)
    if not asset:raise HTTPException(404,"Asset not listed by broker")
    if os.getenv("AI_ANALYSIS_ENABLED","0")!="1":
        raise HTTPException(503,"AI disabled in Railway Variables")
    candidates=frame_cache.get(asset_id,{})
    opts=[item["analysis"] for item in candidates.values() if item["analysis"]["indicators"]]
    if not opts:
        raise HTTPException(422,"Awaiting valid candles for this asset")
    cached=ai_cache.get(asset_id)
    if cached and time.time()-cached["at"]<300:
        return cached["report"]
    # AI is only invoked for the selected asset to prevent provider quota
    # exhaustion from auto-scanning the entire market catalogue.
    chosen,choice_note=await choose_frame(asset["name"],opts)
    if not chosen:
        raise HTTPException(422,"Insufficient data for AI timeframe selection")
    frame=chosen["timeframe"]
    rows=candidates[frame]["candles"]
    try:
        report=await explain(asset_id,rows,chosen,timeframe=frame)
    except AIUnavailable:
        raise HTTPException(503,"AI provider could not respond")
    response={"timeframe":frame,"signal":chosen["signal"],"direction":chosen["direction"],
              "regime":chosen["regime"],"strength":chosen["strength"],
              "reason":chosen["reason"],"explanation":report.get("explanation",""),
              "provider":report.get("provider"),"model":report.get("model"),
              "choice_summary":(choice_note or {}).get("summary",""),
              "candles":rows,"indicators":chosen["indicators"],"at":time.time()}
    ai_cache[asset_id]={"at":time.time(),"report":response}
    return response
