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
from src.ai import AIUnavailable, PROVIDERS, choose_frame, configured_providers, explain, provider_diagnostics
from src.market import Market, PREFERRED
from src.signals import analyze, choose_best, stability_metric, evaluate_historical_signals, live_movement

from src.research import Journal

from src.demo_tournament import Tournament
from src.market_scan import MarketScan
from src.telegram_bot import NEXUSTelegram, secret_for, telegram_token

if os.getenv('EO_BROKER_TOKEN','').strip() and not os.getenv('EXPERT_OPTION_TOKEN','').strip():
    os.environ['EXPERT_OPTION_TOKEN']=os.environ['EO_BROKER_TOKEN']
market=Market()
demo_tournament=Tournament()
market_scan=MarketScan()
journal=Journal()
research_error=None
log=logging.getLogger("uvicorn.error")
results={}
frame_cache={}
studio_cache={}
ai_cache={}
scan_errors={}
login_attempts={}
priority=asyncio.Queue(maxsize=300)
telegram_bot=NEXUSTelegram(market,frame_cache,market.cache,priority)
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
        # Chart availability is independent of indicator warm-up.
        cached=frame_cache.get(asset_id,{})
        for tf in (60,300,900):
            item=cached.get(tf)
            if item and item.get("candles"):
                value={**item["analysis"],"timeframe":tf,"candles":item["candles"],"at":item["at"],"frames":[],"ai":None}
                break
    if not value:
        return {"signal":"WAIT","direction":"flat","reason":"بانتظار وصول بيانات الشموع",
                "candles":[],"indicators":{},"timeframe":None,"regime":"unknown",
                "trend":"unknown","volatility":"unknown","strength":0,"frames":[],"ai":None}
    # Technical result remains visible, but mark it stale rather than make a
    # false live claim when the market feed is down or candles expire.
    age=time.time()-value["at"]
    result=dict(value)
    # This research heuristic was not validated against executed trade outcomes.
    result["research_signal"]=result.get("signal","WAIT")
    result["signal"]="WAIT"
    result["direction"]="flat"
    result["reason"]="الإشارات موقوفة: لم يثبت نجاحها باختبار تاريخي كافٍ."
    if result.get("next_candle"):
        result["next_candle"]=dict(result["next_candle"],direction="flat",scenario="unvalidated")
    result["validated"]=False
    tf=value.get("timeframe") or 60
    rows=value.get("candles") or []
    latest=max((r.get("time",0) for r in rows),default=0)
    result["stale"]=market.status!="connected" or age>max(240,tf*3) or time.time()-latest>max(180,tf*3)
    if result["stale"]:
        result["signal"]="WAIT"
        result["direction"]="flat"
        result["reason"]="التحليل قديم؛ بانتظار بيانات جديدة من السوق"
    return result

async def update_one(asset_id,frame):
    a=known(asset_id)
    if not a or not a["active"]:
        return
    scan_state.update(asset=asset_id,timeframe=frame)
    rows=await asyncio.wait_for(market.candles(asset_id,frame),timeout=5)
    analysis=await asyncio.to_thread(analyze,rows,timeframe=frame)
    try:
        await asyncio.to_thread(journal.observe,asset_id,frame,rows,analysis,a.get('profit'))
    except Exception as exc:
        log.warning('Research journal unavailable: %s',type(exc).__name__)
    cache=frame_cache.setdefault(asset_id,{})
    cache[frame]={"analysis":analysis,"candles":rows,"at":time.time()}
    opts=[v["analysis"] for _,v in sorted(cache.items()) if v.get("analysis")]
    best=choose_best(opts)
    if not best and rows and asset_id not in results:
        results[asset_id]={**analysis,"asset":a,"at":time.time(),"candles":rows,"frames":[],"ai":None}
    if best:
        item=cache[best["timeframe"]]
        results[asset_id]={**best,"asset":a,"at":item["at"],
            "candles":item["candles"],"frames":[{
                "timeframe":x["timeframe"],"signal":x["signal"],
                "strength":x["strength"],"regime":x["regime"],
                "trend":x["trend"]} for x in opts],"ai":None}
        scan_errors.pop(asset_id,None)
        scan_state["last_scan"]=time.time()
    if asset_id==market.watched_asset or asset_id in [x["id"] for x in first_open_assets(market.assets)]:
        asyncio.create_task(refresh_studio_cache(asset_id))


async def live_worker():
    """Track one market from the websocket without network polling every 2s.

    If the stream is quiet, request the selected market at most every 7s.
    The web browser can poll a read-only snapshot every 2s without fabricating
    any candle updates and without generating 2s * total-markets requests.
    """
    last_fallback=0
    last_short=0
    last_watched=None
    while True:
        try:
            market.ingest_live_messages()
            selected=market.watched_asset
            if selected!=last_watched:
                last_watched=selected
                last_fallback=0
            if selected is not None and market.status=="connected":
                if market.subscribed_asset!=selected:
                    await market.watch_asset(selected)
                    if market.watched_asset!=selected:
                        continue
                if time.monotonic()-last_fallback>6:
                    last_fallback=time.monotonic()
                    try:
                        # Retrieve and publish raw candles before indicator/journal work.
                        rows=await market.candles(selected,60)
                        if rows:
                            analysis60=await asyncio.to_thread(analyze,rows,timeframe=60)
                            frame_cache.setdefault(selected,{})[60]={"analysis":analysis60,"candles":rows,"at":time.time()}
                            log.info("EO selected chart asset=%d candles=%d",selected,len(rows))
                            asyncio.create_task(refresh_studio_cache(selected))
                        if time.monotonic()-last_short>30:
                            last_short=time.monotonic()
                            try:
                                short=await asyncio.wait_for(market.candles(selected,5),timeout=5)
                                if short:
                                    analysis5=await asyncio.to_thread(analyze,short,timeframe=5)
                                    frame_cache.setdefault(selected,{})[5]={"analysis":analysis5,"candles":short,"at":time.time()}
                                    asyncio.create_task(refresh_studio_cache(selected))
                            except Exception:
                                pass
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        log.warning("EO selected-market refresh failed: type=%s",type(exc).__name__)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("EO live feed loop: type=%s",type(exc).__name__)
        await asyncio.sleep(.7)


async def maintain():
    while True:
        await market.refresh()
        await asyncio.sleep(35)

async def scanner():
    """Light background warm-up.

    Rotate all active broker markets without opening additional connections.
    The first 16 and watched market receive dedicated refresh slots.
    """
    cursor=0
    other_cursor=0
    while True:
        if market.status!="connected":
            await asyncio.sleep(2)
            continue
        all_open=[a["id"] for a in market.assets if a["active"]]
        open_assets=all_open[:16]
        other_assets=all_open[16:]
        watched=market.watched_asset
        targets=([watched] if watched in open_assets or watched is not None else [])+open_assets
        seen=[]
        for x in targets:
            if x is not None and x not in seen:seen.append(x)
        if not seen:
            await asyncio.sleep(4)
            continue

        # Drain explicit requests first, but process at most one per cycle.
        try:
            requested=priority.get_nowait()
            priority.task_done()
            rid,rtf=requested
            if rid==watched or rid in all_open:
                try:
                    await asyncio.wait_for(update_one(rid,rtf),timeout=6)
                except Exception:
                    pass
        except asyncio.QueueEmpty:
            pass

        if other_assets and cursor%3!=0:
            asset_id=other_assets[other_cursor%len(other_assets)]
            other_cursor+=1
        else:
            asset_id=seen[(cursor//3 if other_assets else cursor)%len(seen)]
        cursor+=1
        if asset_id==watched:
            await asyncio.sleep(.35)
            continue
        try:
            await asyncio.wait_for(update_one(asset_id,60),timeout=6)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            scan_errors[asset_id]=type(exc).__name__
        await asyncio.sleep(1.2)

@asynccontextmanager
async def lifespan(app):
    t1=asyncio.create_task(maintain())
    t2=asyncio.create_task(scanner())
    t3=asyncio.create_task(live_worker())
    t4=asyncio.create_task(demo_tournament.worker(market,analyze,market_scan))
    t5=asyncio.create_task(market_scan.worker(market,analyze))
    t6=asyncio.create_task(telegram_bot.startup())
    try:
        yield
    finally:
        for t in (t1,t2,t3,t4,t5,t6):t.cancel()
        for t in (t1,t2,t3,t4,t5):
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
            "ai_available":configured_providers(),
            "watched_asset":market.watched_asset,
            "live_stream_active":market.live_snapshot(market.watched_asset,60)["fresh"] if market.watched_asset is not None else False}

def chart_snapshot(asset_id):
    # Read all caches, including raw history, independently of signal status.
    candidates=[]
    for tf in (60,300,900):
        item=frame_cache.get(asset_id,{}).get(tf)
        if item and item.get("candles"):
            candidates.append((tf,item["candles"],item.get("analysis",{})))
        raw=market.cache.get((asset_id,tf))
        if raw and raw[1]:
            candidates.append((tf,raw[1],{}))
    v=results.get(asset_id)
    if v and v.get("candles"):
        candidates.append((v.get("timeframe") or 60,v["candles"],v))
    if not candidates:return None
    # Latest candle timestamp first; prefer one-minute chart on equal recency.
    tf,rows,q=max(candidates,key=lambda item:(item[1][-1]["time"],-item[0],len(item[1])))
    if not q.get("indicators"):
        existing=frame_cache.get(asset_id,{}).get(tf)
        q=(existing or {}).get("analysis",{})
    return {"asset_id":asset_id,"candles":rows[-120:],"timeframe":tf,
            "indicators":q.get("indicators",{}),"trend":q.get("trend","unknown"),
            "regime":q.get("regime","unknown"),"stale":market.status!="connected" or time.time()-rows[-1]["time"]>max(180,tf*3),
            "state":"cached"}

@app.get("/api/assets",dependencies=[Depends(auth)])
def assets():
    out=[]
    auto={a["id"] for a in first_open_assets(market.assets)}
    for a in market.assets:
        q=public_result(a["id"])
        row=dict(a,signal="WAIT",strength=q.get("strength",0),regime=q.get("regime","unknown"),
                 trend=q.get("trend","unknown"),stale=q.get("stale",True),timeframe=q.get("timeframe"),
                 spark=[r["close"] for r in q.get("candles",[])[-24:]])
        if a["id"] in auto or a["id"]==market.watched_asset:
            snap=chart_snapshot(a["id"])
            if snap:row["chart"]=snap
        out.append(row)
    return out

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

@app.get("/api/validation/{asset_id}",dependencies=[Depends(auth)])
def validation(asset_id:int):
    a=known(asset_id)
    if not a:
        raise HTTPException(404,"Asset not listed by broker")
    cached=frame_cache.get(asset_id,{})
    return {
        "asset":a["name"],"status":"UNVALIDATED",
        "frames":[evaluate_historical_signals(item["candles"],tf,a["profit"])
                  for tf,item in sorted(cached.items())],
        "summary":"Signals remain disabled until a forward-tested strategy is independently validated against real settlement and current payout."
    }


@app.post("/api/scan/{asset_id}",dependencies=[Depends(auth)])
async def enqueue(asset_id:int):
    a=known(asset_id)
    if not a or not a["active"]:
        raise HTTPException(404,"Asset unavailable")
    market.watched_asset=asset_id
    while not priority.empty():
        try:
            priority.get_nowait();priority.task_done()
        except asyncio.QueueEmpty:
            break
    if not priority.full():
        priority.put_nowait((asset_id,60))
    return {"queued":True,"asset_id":asset_id}

@app.post("/api/watch/{asset_id}",dependencies=[Depends(auth)])
async def watch(asset_id:int):
    a=known(asset_id)
    if not a or not a["active"]:
        raise HTTPException(404,"Market unavailable")
    market.watched_asset=asset_id
    asyncio.create_task(refresh_studio_cache(asset_id))
    # Subscription is handled by live_worker; rapid UI switches never queue stale watches.
    return {"watching":asset_id,"subscribed":market.subscribed_asset==asset_id,"source":"Expert Option"}


@app.get("/api/live/{asset_id}",dependencies=[Depends(auth)])
def live(asset_id:int):
    a=known(asset_id)
    if a is None:
        raise HTTPException(404,"Market unknown")
    scan=chart_snapshot(asset_id) or public_result(asset_id)
    tf=scan.get("timeframe") or 60
    streamed=market.live_snapshot(asset_id,tf)
    candles=list(scan.get("candles") or [])
    if streamed["fresh"] and streamed["candle"]:
        r=streamed["candle"]
        if candles and r["time"]==candles[-1]["time"]:
            old=candles[-1]
            candles[-1]={"time":r["time"],"open":old["open"],
                         "high":max(old["high"],r["high"]),
                         "low":min(old["low"],r["low"]),
                         "close":r["close"]}
        elif not candles or r["time"]>candles[-1]["time"]:
            candles.append(r)
    candles=candles[-120:]
    movement=live_movement(candles,timeframe=tf) if candles else {"direction":"unknown","change_percent":None,"basis":"none","forming":False}
    base_analysis=(frame_cache.get(asset_id,{}).get(tf) or {}).get("analysis")
    provisional=dict(base_analysis) if base_analysis else None
    if provisional:
        provisional.update(signal="WAIT",direction="flat",validated=False,
                           reason="إشارات التداول موقوفة لحين التحقق من النتائج.")
        provisional["next_candle"]=dict(provisional.get("next_candle") or {},direction="flat",scenario="unvalidated")
    return {"asset_id":asset_id,"timeframe":tf,"candles":candles,
            "last_stream_at":streamed["received_at"],"stream_fresh":streamed["fresh"],
            "source":streamed["source"] if streamed["fresh"] else "history_refresh",
            "provisional":provisional,"live_movement":movement,"server_time":time.time()}


@app.get("/api/stable",dependencies=[Depends(auth)])
def stable():
    """Rank all active markets with fresh comparable 1m ATR & return-volatility.
    This measures calmness only; it is not a prediction of profitable trades.
    """
    observed=[]
    unavailable=0
    active=[a for a in market.assets if a["active"]]
    for a in active:
        cached=frame_cache.get(a["id"],{}).get(60)
        if not cached or time.time()-cached["at"]>210:
            unavailable+=1
            continue
        analysis=cached["analysis"]
        metric=stability_metric(analysis)
        if metric is None:
            unavailable+=1
            continue
        indicators=analysis["indicators"]
        observed.append({"id":a["id"],"name":a["name"],
                         "payout":a["profit"],"regime":analysis["regime"],
                         "signal":"WAIT","trend":analysis["trend"],
                         "atr_percent":indicators["ATR%"],
                         "return_volatility_percent":indicators["Volatility%"],
                         "score":metric,"last_scan":cached["at"]})
    observed.sort(key=lambda x:(x["score"],x["name"]))
    return {"ranked":observed,"scanned":len(observed),"total":len(active),
            "unavailable":unavailable,
            "method":"normalized ATR% (65%) + return volatility% (35%) on fresh 1m candles",
            "warning":"Low volatility is NOT a guarantee of winning trades."}


@app.post("/api/stable/scan",dependencies=[Depends(auth)])
def stable_scan():
    queued=0
    for a in [x for x in market.assets if x["active"]][:16]:
        if not priority.full():
            priority.put_nowait((a["id"],60));queued+=1
    return {"queued":queued,"total_active":sum(a["active"] for a in market.assets),"scope":"first_16"}


@app.post("/api/ai/{asset_id}",dependencies=[Depends(auth)])
async def ai_review(asset_id:int, lang:str='ar'):
    if lang not in ('ar','en'):
        raise HTTPException(400,'Unsupported language')
    asset=known(asset_id)
    if not asset:raise HTTPException(404,"Asset not listed by broker")
    if os.getenv("AI_ANALYSIS_ENABLED","0")!="1":
        raise HTTPException(503,"AI disabled in Railway Variables")
    candidates=frame_cache.get(asset_id,{})
    opts=[analyze(item["candles"],timeframe=tf) for tf,item in candidates.items()]
    opts=[x for x in opts if x["indicators"]]
    if not opts:
        raise HTTPException(422,"Awaiting valid candles for this asset")
    cache_key=(asset_id,lang)
    cached=ai_cache.get(cache_key)
    if cached and time.time()-cached["at"]<300:
        return cached["report"]
    # AI is only invoked for the selected asset to prevent provider quota
    # exhaustion from auto-scanning the entire market catalogue.
    chosen,choice_note=await choose_frame(asset["name"],opts,lang=lang)
    if not chosen:
        raise HTTPException(422,"Insufficient data for AI timeframe selection")
    frame=chosen["timeframe"]
    rows=[r for r in candidates[frame]["candles"] if r["time"]+frame<=time.time()]
    try:
        diagnostic=dict(chosen,signal="WAIT",direction="flat",next_candle={"scenario":"unvalidated"},validated=False)
        report=await explain(asset_id,rows,diagnostic,timeframe=frame,lang=lang)
    except AIUnavailable:
        raise HTTPException(503,"AI provider could not respond")
    response={"timeframe":frame,"signal":"WAIT","direction":"flat",
              "regime":chosen["regime"],"strength":chosen["strength"],
              "reason":chosen["reason"],"explanation":report.get("explanation",""),
              "provider":report.get("provider"),"model":report.get("model"),
              "choice_summary":(choice_note or {}).get("summary",""),
              "candles":rows,"indicators":chosen["indicators"],"at":time.time()}
    response["next_candle"]=dict(chosen.get("next_candle") or {},direction="flat",scenario="unvalidated")
    response["validated"]=False
    response["research_signal"]=chosen["signal"]
    ai_cache[cache_key]={"at":time.time(),"report":response}
    return response

@app.get("/api/research",dependencies=[Depends(auth)])
def research(asset_id:int|None=None):
    if asset_id is not None and known(asset_id) is None:
        raise HTTPException(404,"Unknown market")
    try:
        return journal.summary(asset_id)
    except Exception:
        raise HTTPException(503,"Research journal unavailable")

@app.get("/api/release")
def release():
    return {"version":"15.0-gpt-studio","signals_enabled":False}


# Extended intervals are sampled on demand for the selected market only.
# Do not interpret candle period as the duration of a binary option.
from src.intervals import aggregate, parse_selection
DESK_FRAMES=(5,15,30,60,120,180,300,600,900)
desk_lock=asyncio.Lock()
desk_last=0.0
chat_lock=asyncio.Lock()

@app.get("/api/models",dependencies=[Depends(auth)])
def models():
    items=[]
    for p,v in PROVIDERS.items():
        model=(os.getenv(v[1],v[2]).strip() or v[2])
        configured=bool(os.getenv(v[0],"").strip())
        usable=not (p=="opencode" and model.lower().endswith("-free"))
        items.append({"id":p,"model":model,"configured":configured,"usable":usable})
    return {"providers":items,"enabled":os.getenv("AI_ANALYSIS_ENABLED")=="1","diagnostics":provider_diagnostics()}

def technical_fallback(available,lang):
    if not available:
        return None,None
    def rank(item):
        regime=item.get("regime")
        indicators=item.get("indicators") or {}
        return (1 if regime=="trending" else 0,
                item.get("samples",0),
                -float(indicators.get("ATR%",999999)))
    chosen=max(available.values(),key=rank)
    tf=chosen["frame"]
    trend=chosen.get("trend","unknown")
    atr=(chosen.get("indicators") or {}).get("ATR%")
    rsi=(chosen.get("indicators") or {}).get("RSI")
    if lang=="en":
        summary=f"AI providers are unavailable, so this is a technical fallback, not AI output. Interval {tf}s has the strongest usable data coverage. Observed trend: {trend}; ATR: {atr}; RSI: {rsi}."
    else:
        summary=f"تعذر وصول مزودي الذكاء الاصطناعي، لذلك هذه قراءة فنية احتياطية وليست ناتج AI. الإطار {tf} ثانية هو أوضح إطار متاح من ناحية اكتمال البيانات. الترند المرصود: {trend}، ATR: {atr}، RSI: {rsi}."
    return dict(chosen),summary

from src.microstructure import candle_report

def descriptive(rows,tf):
    # No fabricated candles, future timestamps, or mixed intervals.
    now=time.time()
    closed=sorted({int(r["time"]):r for r in rows if r["time"]+tf<=now}.values(),key=lambda r:r["time"])
    q=analyze(closed,timeframe=tf)
    if not closed or now-closed[-1]["time"]>max(15,3*tf) or not q["indicators"]:
        return {"frame":tf,"status":"insufficient","samples":len(closed)}
    ind=q["indicators"]
    recent=closed[-20:]
    high=max(r["high"] for r in recent)
    low=min(r["low"] for r in recent)
    return {"frame":tf,"status":"available","samples":len(closed),"last_candle":closed[-1]["time"],
            "trend":q["trend"],"regime":q["regime"],"indicators":ind,
            "range_high":high,"range_low":low,
            "pattern":q.get("next_candle",{}).get("pattern"),
            "close":closed[-1]["close"],"microstructure":candle_report(closed,tf,now)}

def build_studio_frames(asset_id):
    raw={}
    for tf in (5,60,300,900):
        item=frame_cache.get(asset_id,{}).get(tf)
        if item and item.get("candles"):
            raw[tf]=list(item["candles"][-500:])
            continue
        cached=market.cache.get((asset_id,tf))
        raw[tf]=list(cached[1][-500:]) if cached and cached[1] else []
    snap=chart_snapshot(asset_id)
    if snap and snap.get("candles"):
        tf=int(snap.get("timeframe") or 60)
        if tf in (5,60,300,900) and not raw.get(tf):
            raw[tf]=list(snap["candles"][-500:])
    now=time.time()
    for target,source in ((15,5),(30,5),(120,60),(180,60),(600,60)):
        raw[target]=aggregate(raw.get(source,[]),source,target,now)
    frames=[]
    for tf in DESK_FRAMES:
        rows=raw.get(tf,[])
        item=descriptive(rows,tf)
        if item["status"]=="available":
            closed=[r for r in rows if r["time"]+tf<=now]
            item["recent_ohlc"]=[[r[k] for k in ("time","open","high","low","close")] for r in closed[-16:]]
        frames.append(item)
    return frames

def publish_studio_cache(asset_id):
    started=time.perf_counter()
    frames=build_studio_frames(asset_id)
    studio_cache[asset_id]={"frames":frames,"at":time.time(),"build_ms":round((time.perf_counter()-started)*1000,1)}
    return frames

async def refresh_studio_cache(asset_id):
    try:
        return await asyncio.wait_for(asyncio.to_thread(publish_studio_cache,asset_id),timeout=2.0)
    except Exception as exc:
        log.warning("Studio cache refresh failed asset=%s type=%s",asset_id,type(exc).__name__)
        return None

def cached_studio_frames(asset_id):
    cached=studio_cache.get(asset_id)
    if cached and time.time()-cached["at"]<45:
        return cached["frames"]
    # Never do heavy work here. A request returns cached data or warming state.
    return cached["frames"] if cached else []

@app.get("/api/studio-snapshot/{asset_id}",dependencies=[Depends(auth)])
async def studio_snapshot(asset_id:int, lang:str="ar"):
    asset=known(asset_id)
    if not asset or not asset["active"]:
        raise HTTPException(404,"Market unavailable")
    if lang not in ("ar","en"):
        raise HTTPException(400,"Invalid language")
    frames=cached_studio_frames(asset_id)
    if not frames:
        try:
            frames=await asyncio.wait_for(asyncio.to_thread(publish_studio_cache,asset_id),timeout=1.2)
        except asyncio.TimeoutError:
            return {"chosen":None,"checked":0,"usable":0,"explanation":None,
                    "source":"warming","error":"warming","validated":False}
    available={x["frame"]:x for x in frames if x["status"]=="available"}
    fallback,summary=technical_fallback(available,lang)
    if fallback:
        fallback.pop("recent_ohlc",None)
    return {"chosen":fallback,"checked":len(frames),"usable":len(available),
            "explanation":summary,"source":"technical_cache","validated":False,
            "cache_age":round(time.time()-studio_cache.get(asset_id,{}).get("at",time.time()),2)}

@app.post("/api/studio-ai/{asset_id}",dependencies=[Depends(auth)])
async def studio_ai(asset_id:int,request:Request):
    import json
    asset=known(asset_id)
    if not asset or not asset["active"]:
        raise HTTPException(404,"Market unavailable")
    body=await request.json()
    lang=body.get("lang","ar");provider=body.get("provider","auto")
    prefs=str(body.get("preferences",""))[:1000]
    if lang not in ("ar","en") or provider not in ("auto",*PROVIDERS):
        raise HTTPException(400,"Invalid settings")
    frames=cached_studio_frames(asset_id)
    if not frames:
        try:
            frames=await asyncio.wait_for(asyncio.to_thread(publish_studio_cache,asset_id),timeout=1.2)
        except asyncio.TimeoutError:
            return {"error":"warming","chosen":None,"checked":0,"usable":0,"validated":False}
    available={x["frame"]:x for x in frames if x["status"]=="available"}
    if not available:
        return {"error":"no_data","chosen":None,"checked":len(frames),"usable":0,"validated":False}
    data={"market":asset["name"],"frames":frames,"preferences":prefs}
    prompt=("You are a historical market research assistant. Answer in "+("Arabic" if lang=="ar" else "English")+
            ". Compare ONLY the available completed-candle evidence. Select exactly ONE descriptive chart interval. "
            "Do not give trade instructions, expiry, guaranteed result or win probability. "
            "Return strict JSON only: {\"frame\":60,\"summary\":\"brief explanation\"}. Data JSON: "+
            json.dumps(data,ensure_ascii=False))
    try:
        answer=await asyncio.wait_for(
            explain(asset_id,[],{"signal":"WAIT"},selected=provider,prompt_override=prompt,lang=lang),
            timeout=9)
        try:
            tf,summary=parse_selection(answer["explanation"],available)
        except (ValueError,TypeError,KeyError):
            fallback,summary=technical_fallback(available,lang)
            if fallback:fallback.pop("recent_ohlc",None)
            return {"chosen":fallback,"checked":len(frames),"usable":len(available),
                    "explanation":summary,"provider":answer.get("provider"),"model":answer.get("model"),
                    "error":"invalid_ai_response","validated":False}
        chosen=dict(available[tf]);chosen.pop("recent_ohlc",None)
        return {"chosen":chosen,"checked":len(frames),"usable":len(available),
                "explanation":summary,"provider":answer["provider"],"model":answer["model"],
                "validated":False}
    except (AIUnavailable,asyncio.TimeoutError):
        fallback,summary=technical_fallback(available,lang)
        if fallback:fallback.pop("recent_ohlc",None)
        return {"chosen":fallback,"checked":len(frames),"usable":len(available),
                "explanation":summary,"provider":None,"model":None,"error":"ai_unavailable",
                "diagnostics":provider_diagnostics(),"validated":False}

@app.post("/api/studio/{asset_id}",dependencies=[Depends(auth)])
async def studio(asset_id:int,request:Request):
    import json
    asset=known(asset_id)
    if not asset or not asset["active"]:
        raise HTTPException(404,"Market unavailable")
    body=await request.json()
    if not isinstance(body,dict):
        raise HTTPException(400,"Invalid request")
    lang=body.get("lang","ar")
    provider=body.get("provider","auto")
    mode=body.get("mode","review")
    question=str(body.get("question",""))[:1200]
    prefs=str(body.get("preferences",""))[:1000]
    if lang not in ("ar","en") or provider not in ("auto",*PROVIDERS) or mode not in ("review","chat"):
        raise HTTPException(400,"Invalid settings")

    # IMPORTANT: do not perform broker network requests here.
    # A review must never hold the market websocket lock or block the next market.
    raw={}
    for tf in (5,60,300,900):
        item=frame_cache.get(asset_id,{}).get(tf)
        if item and item.get("candles"):
            raw[tf]=list(item["candles"])
            continue
        cached=market.cache.get((asset_id,tf))
        raw[tf]=list(cached[1]) if cached and cached[1] else []

    snap=chart_snapshot(asset_id)
    if snap and snap.get("candles"):
        tf=int(snap.get("timeframe") or 60)
        if tf in (5,60,300,900) and not raw.get(tf):
            raw[tf]=list(snap["candles"])

    now=time.time()
    for target,source in ((15,5),(30,5),(120,60),(180,60),(600,60)):
        raw[target]=aggregate(raw.get(source,[]),source,target,now)

    frames=[]
    for tf in DESK_FRAMES:
        rows=raw.get(tf,[])
        item=descriptive(rows,tf)
        if item["status"]=="available":
            closed=[r for r in rows if r["time"]+tf<=now]
            item["recent_ohlc"]=[[r[k] for k in ("time","open","high","low","close")] for r in closed[-16:]]
        frames.append(item)

    available={x["frame"]:x for x in frames if x["status"]=="available"}
    if mode=="review" and not available:
        return {"chosen":None,"checked":len(frames),"usable":0,"explanation":None,
                "error":"no_data","validated":False}

    data={"market":asset["name"],"frames":frames,"mode":mode,
          "question":question,"preferences":prefs}
    prompt=("You are a historical market research assistant. Answer in "+("Arabic" if lang=="ar" else "English")+
            ". Compare available completed candle evidence, trend, volatility, recent range and conflicts. "
            "Do not give entry/exit direction, trade expiry, guaranteed results, or win probability. "
            "User preferences customize presentation only. Data JSON: "+json.dumps(data,ensure_ascii=False))
    if mode=="review":
        prompt+=(" Select exactly ONE available chart interval for descriptive analysis, not a trade duration. "
                 "Return strict JSON only: {\"frame\":60,\"summary\":\"brief explanation of the selected interval, trend, volatility, levels and why it is informative\"}. "
                 "Only use a frame marked available. Do not list all intervals.")

    try:
        answer=await asyncio.wait_for(
            explain(asset_id,[],{"signal":"WAIT"},selected=provider,prompt_override=prompt,lang=lang),
            timeout=9)
        if mode=="review":
            try:
                tf,summary=parse_selection(answer["explanation"],available)
            except (ValueError,TypeError,KeyError):
                fallback,summary=technical_fallback(available,lang)
                if fallback:
                    fallback.pop("recent_ohlc",None)
                return {"chosen":fallback,"checked":len(frames),"usable":len(available),
                        "explanation":summary,"provider":answer.get("provider"),
                        "model":answer.get("model"),"error":"invalid_ai_response","validated":False}
            chosen=dict(available[tf]);chosen.pop("recent_ohlc",None)
            return {"chosen":chosen,"checked":len(frames),"usable":len(available),
                    "explanation":summary,"provider":answer["provider"],"model":answer["model"],
                    "validated":False}
        return {"explanation":answer["explanation"],"provider":answer["provider"],
                "model":answer["model"],"validated":False}
    except (AIUnavailable,asyncio.TimeoutError):
        fallback,summary=technical_fallback(available,lang)
        if fallback:
            fallback.pop("recent_ohlc",None)
        return {"chosen":fallback if mode=="review" else None,
                "checked":len(frames),"usable":len(available),
                "explanation":summary if mode=="review" else None,
                "provider":None,"model":None,"error":"ai_unavailable",
                "diagnostics":provider_diagnostics(),"validated":False}


def first_open_assets(assets,limit=16):
    """Keep actual broker order, not payout or speculative probability."""
    return [a for a in assets if a.get("active")][:limit]

@app.get("/api/watchlist",dependencies=[Depends(auth)])
def watchlist():
    chosen=first_open_assets(market.assets) if market.status=="connected" else []
    return {"ids":[a["id"] for a in chosen],"total_open":sum(bool(a.get("active")) for a in market.assets),
            "source":"broker_available","limit":16}

@app.get("/api/chart/{asset_id}",dependencies=[Depends(auth)])
async def chart_history(asset_id:int):
    a=known(asset_id)
    if not a:raise HTTPException(404,"Market unknown")
    snap=chart_snapshot(asset_id)
    if snap:return snap
    if not a["active"] or market.status!="connected":
        return {"asset_id":asset_id,"candles":[],"state":"unavailable","stale":True}
    # Do not wait for a busy websocket lock in an HTTP request. The selected
    # market worker retrieves history, and the browser polls the cache.
    market.watched_asset=asset_id
    return {"asset_id":asset_id,"candles":[],"state":"loading","stale":True}

@app.get("/api/candle-lab/{asset_id}",dependencies=[Depends(auth)])
def candle_lab(asset_id:int):
    if not known(asset_id):raise HTTPException(404,"Unknown market")
    snap=chart_snapshot(asset_id)
    if not snap:return {"status":"insufficient","asset_id":asset_id}
    report=candle_report(snap["candles"],snap["timeframe"])
    return dict(report,asset_id=asset_id,validated=False)


@app.get("/api/demo",dependencies=[Depends(auth)])
async def demo_status():
    try:return demo_tournament.summary()
    except Exception:raise HTTPException(503,"Demo storage unavailable")

@app.post("/api/demo/start/{asset_id}",dependencies=[Depends(auth)])
async def demo_start(asset_id:int):
    a=known(asset_id)
    if market.status!="connected" or not a or not a["active"]:
        raise HTTPException(409,"Choose an active EO market first")
    try:return demo_tournament.start(a)
    except ValueError as exc:raise HTTPException(409,str(exc))
    except Exception:raise HTTPException(503,"Demo storage unavailable")

@app.post("/api/demo/stop",dependencies=[Depends(auth)])
async def demo_stop():
    try:return demo_tournament.stop()
    except Exception:raise HTTPException(503,"Demo storage unavailable")


@app.get("/api/market-scan",dependencies=[Depends(auth)])
async def market_scan_status():
    return market_scan.snapshot

@app.post("/api/demo/start",dependencies=[Depends(auth)])
async def demo_start_all():
    if market.status!="connected" or not any(a["active"] for a in market.assets):
        raise HTTPException(409,"EO markets are not available yet")
    try:return demo_tournament.start({"id":-1,"name":"All active EO markets"})
    except ValueError as exc:raise HTTPException(409,str(exc))
    except Exception:raise HTTPException(503,"Demo storage unavailable")


@app.post("/telegram/webhook")
async def telegram_webhook(request:Request):
    """Telegram webhook only: requires secret_token header from Telegram."""
    token=telegram_token()
    if not token:
        raise HTTPException(404, "Bot not configured")
    incoming=request.headers.get("X-Telegram-Bot-Api-Secret-Token","")
    if not secrets.compare_digest(incoming,secret_for(token)):
        raise HTTPException(403,"Invalid webhook secret")
    if int(request.headers.get("content-length","0") or "0")>65536:
        raise HTTPException(413,"Too large")
    body=await request.json()
    if not isinstance(body,dict) or not isinstance(body.get("update_id"),int):
        raise HTTPException(400,"Invalid update")
    # Telegram webhook must acknowledge promptly, without waiting for broker IO.
    asyncio.create_task(telegram_bot.handle(body))
    return {"ok":True}

@app.get("/api/telegram-status",dependencies=[Depends(auth)])
def telegram_status():
    return {"configured":bool(telegram_token()),"mode":"webhook","signals_validated":False,
            "execution_enabled":False,"market_feed":market.status}
