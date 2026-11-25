import asyncio
import os
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import FileResponse
from src.market import Market
from src.signals import analyze
from src.ai import explain, configured_providers, AIUnavailable

market = Market()
security = HTTPBasic()

def auth(c: HTTPBasicCredentials = Depends(security)):
    password = os.getenv('DASHBOARD_PASSWORD', '')
    if not password or not secrets.compare_digest(c.username, 'admin') or not secrets.compare_digest(c.password, password):
        raise HTTPException(401, 'Unauthorized', headers={'WWW-Authenticate':'Basic'})

async def worker():
    while True:
        await market.refresh()
        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(worker())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await market.close()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

@app.get('/health')
def health():
    return {'ok': True}

@app.get('/', dependencies=[Depends(auth)])
def home():
    return FileResponse(Path(__file__).with_name('index.html'))

@app.get('/api/status', dependencies=[Depends(auth)])
def status():
    return {'status':market.status}

@app.get('/api/assets', dependencies=[Depends(auth)])
def assets():
    return market.assets if market.status == 'connected' else []

@app.get('/api/analysis/{asset}', dependencies=[Depends(auth)])
async def analysis(asset: int):
    try:
        rows = await market.candles(asset)
        return {'candles':rows, **analyze(rows)}
    except ValueError:
        raise HTTPException(400, 'Invalid asset')
    except Exception:
        raise HTTPException(503, 'Market data unavailable')

@app.get('/api/ai/providers', dependencies=[Depends(auth)])
def ai_providers():
    return {'enabled':os.getenv('AI_ANALYSIS_ENABLED','0') == '1',
            'available':configured_providers()}

@app.post('/api/ai/analysis/{asset}', dependencies=[Depends(auth)])
async def ai_analysis(asset: int, provider: str='auto'):
    if provider not in ('auto', 'groq', 'gemini', 'opencode'):
        raise HTTPException(400, 'Invalid provider')
    if os.getenv('AI_ANALYSIS_ENABLED','0') != '1':
        raise HTTPException(503, 'AI is disabled')
    try:
        rows = await market.candles(asset)
        technical = analyze(rows)
        if technical['signal'] == 'WAIT' and not technical['indicators']:
            raise HTTPException(422, 'Insufficient recent market data')
        return await explain(asset, rows, technical, selected=provider)
    except ValueError:
        raise HTTPException(400, 'Invalid asset')
    except AIUnavailable as e:
        raise HTTPException(503, str(e))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Market or AI data unavailable')
