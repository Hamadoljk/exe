import asyncio, os, secrets, time, hmac, hashlib
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from src.market import Market
from src.signals import analyze
from src.ai import choose_frame

market=Market()
results={}
login_attempts={}
scan_lock=asyncio.Lock()

def cookie_value():
    p=os.getenv('DASHBOARD_PASSWORD','')
    return hmac.new(p.encode(),b'EO-dashboard-v2',hashlib.sha256).hexdigest()

def auth(request: Request):
    p=os.getenv('DASHBOARD_PASSWORD','')
    if not p or not secrets.compare_digest(request.cookies.get('eo_session',''),cookie_value()):
        raise HTTPException(401,'Login required')

async def scan(asset):
    async with scan_lock:
        options=[]
        candles={}
        for tf in (60,300,900):
            try:
                rows=await market.candles(asset,tf)
                candles[tf]=rows
                options.append(dict(analyze(rows,timeframe=tf),timeframe=tf))
            except Exception:
                continue
        best,ai=await choose_frame(asset,options)
        if best is None:
            results[asset]={'signal':'WAIT','reason':'بيانات حديثة غير كافية','candles':[],'indicators':{},'at':time.time(),'ai':None}
        else:
            results[asset]=dict(best,candles=candles[best['timeframe']],at=time.time(),ai=ai)
        return results[asset]

async def worker():
    while True:
        await market.refresh()
        if market.status=='connected':
            for a in list(market.assets):
                if a['active']:
                    try:
                        await scan(a['id'])
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        continue
                    await asyncio.sleep(2)
        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(worker())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError): await task
    await market.close()

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

@app.get('/health')
def health(): return {'ok':True}

@app.get('/')
def home():
    return FileResponse(Path(__file__).with_name('index.html'),headers={'Cache-Control':'no-store'})

@app.post('/login')
async def login(request:Request):
    ip=request.client.host if request.client else 'unknown'
    now=time.monotonic()
    attempts=[t for t in login_attempts.get(ip,[]) if now-t<60]
    if len(attempts)>=5: raise HTTPException(429,'Try again later')
    login_attempts[ip]=attempts+[now]
    body=await request.json()
    p=os.getenv('DASHBOARD_PASSWORD','')
    if not p or not secrets.compare_digest(str(body.get('password','')).encode(),p.encode()):
        raise HTTPException(401,'Incorrect password')
    login_attempts.pop(ip,None)
    r=JSONResponse({'ok':True})
    r.set_cookie('eo_session',cookie_value(),httponly=True,secure=True,samesite='strict',max_age=86400)
    return r

@app.get('/api/status',dependencies=[Depends(auth)])
def status():
    return {'status':market.status,'scanned':sum(1 for a in market.assets if a['active'] and a['id'] in results),'total':sum(a['active'] for a in market.assets)}

def current(a):
    r=results.get(a,{})
    if time.time()-r.get('at',0)>max(180,r.get('timeframe',60)*3):
        return {'signal':'WAIT','reason':'بانتظار تحديث البيانات','candles':[],'indicators':{},'ai':None}
    return r

@app.get('/api/assets',dependencies=[Depends(auth)])
def assets():
    return [dict(a,signal=current(a['id']).get('signal','WAIT'),spark=[r['close'] for r in current(a['id']).get('candles',[])[-24:]]) for a in market.assets] if market.status=='connected' else []

@app.get('/api/analysis/{asset}',dependencies=[Depends(auth)])
def analysis(asset:int):
    if market.status!='connected': raise HTTPException(503,'Market unavailable')
    return current(asset)
