"""Read-only Expert Option market feed with safe diagnostics.

The upstream library at the pinned revision has a broken constructor and an
obsolete websocket signature; src.eo_adapter repairs those pieces.
No order-placement action is available from this module.
"""
import asyncio
import json
import logging
import math
import os
import time
from uuid import uuid4

import pandas as pd
from ExpertOptionsToolsV2.constants import SERVERS
from src.eo_adapter import create_readonly_client

log = logging.getLogger("uvicorn.error")

ALLOWED = frozenset({
    "ping","multipleAction","userGroup","profile","assets","getCurrency",
    "getCountries","environment","defaultSubscribeCandles","setTimeZone",
    "getCandlesTimeframes","setContext","subscribeCandles",
    "assetHistoryCandles","getAssetCandlesTimeframes","unsubscribeCandles"
})

PREFERRED = (
    "EUR/USD","Smarty","AI Index","AUD/USD","GBP/USD","EUR/AUD",
    "EUR/GBP","Coffee","Natural Gas","Palladium","USD/KES",
    "USD/EGP","USD/MXN","USD/BRL","SAR/CNY","Corn",
    "GBP/CAD","QQQ","Luxury Index","Cricket Index","Sugar",
    "Wheat","USD/PKR","AUD/CAD","EUR/SAR","Saudi Aramco",
    "Saudi National","USD/CHF","Football Index","USD/CAD",
    "Brent Oil","Tesla","Facebook","Apple","US Dollar Index",
    "Google","Amazon","Netflix","General Motors","USD/JPY","Ford",
    "Baidu","YUM","Goldman","Microsoft","Alibaba","Lockheed",
    "IBM","McDonald","Disney","Coca-Cola","S&P 500","Cisco",
    "Platinum","Gold Shares","Financial","Real Estate",
    "AUD/JPY","Citigroup","US Natural Gas",
)

class Market:
    def __init__(self):
        self.client=None
        self.assets=[]
        self.lock=asyncio.Lock()
        self.status="offline"
        self.error_code=None
        self.last_attempt=0
        self.last_connected=0
        self.cache={}
        self.last_exception_type=None

    async def close(self):
        client=self.client
        self.client=None
        if client:
            try:
                await asyncio.wait_for(client.disconnect(),5)
            except Exception:
                pass

    def _asset_list(self, raw):
        out=[]
        seen=set()
        for a in raw:
            if not isinstance(a,dict): continue
            try: asset_id=int(a.get("id"))
            except (ValueError,TypeError): continue
            if asset_id in seen: continue
            seen.add(asset_id)
            name=str(a.get("name") or a.get("symbol") or a.get("display_name") or asset_id)
            active=a.get("is_active")
            if active is None: active=a.get("isActive",True)
            try: profit=float(a.get("profit") or 0)
            except (ValueError,TypeError): profit=0
            out.append({"id":asset_id,"name":name,"active":bool(active),"profit":profit})
        names=[x.lower() for x in PREFERRED]
        def sort(a):
            low=a["name"].lower().replace(" ","")
            index=next((i for i,n in enumerate(names)
                       if n.replace(" ","").lower() in low),len(names))
            return (0 if index<len(names) else 1,index,not a["active"],-a["profit"],a["name"])
        out.sort(key=sort)
        return out

    async def connect(self):
        token=os.getenv("EXPERT_OPTION_TOKEN","").strip()
        self.last_attempt=time.time()
        if not token:
            self.status="missing_token"
            self.error_code="missing_token"
            raise RuntimeError("Token not configured")
        if os.getenv("EO_AUTHORIZED","0")!="1":
            self.status="configuration_required"
            self.error_code="disabled_by_configuration"
            raise RuntimeError("Connection disabled")
        if self.client and self.client.client.connected and self.assets:
            return
        await self.close()
        server=os.getenv("EXPERT_OPTION_SERVER","EUROPE")
        if server not in SERVERS: server="EUROPE"
        self.status="connecting"
        client=create_readonly_client(token,SERVERS[server])
        ws=client.client
        original=ws.send

        async def guarded(payload):
            data=json.loads(payload)
            def permitted(item):
                action=item.get("action")
                if action not in ALLOWED:
                    raise RuntimeError("Blocked unsupported action")
                if action=="multipleAction":
                    for item2 in item.get("message",{}).get("actions",[]):
                        permitted(item2)
            permitted(data)
            await original(payload)
        ws.send=guarded
        self.client=client
        self.status="authenticating"
        await asyncio.wait_for(client.connect(),timeout=36)
        self.status="loading_assets"
        raw=await asyncio.wait_for(client.fetch_assets(),timeout=12)
        self.assets=self._asset_list(raw)
        if not self.assets:
            raise RuntimeError("No assets received")
        self.status="connected"
        self.error_code=None
        self.last_connected=time.time()
        log.info("EO connected; available_asset_count=%d active_asset_count=%d",
                 len(self.assets),sum(x["active"] for x in self.assets))

    async def refresh(self):
        async with self.lock:
            try:
                await self.connect()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Never log exception strings or websocket payloads: they may
                # contain session credentials from the unofficial library.
                stage=self.status
                kind=type(exc).__name__
                self.last_exception_type=kind
                self.error_code=kind.lower()+"_at_"+stage
                if stage not in ("missing_token","configuration_required"):
                    self.status="connection_failed"
                log.warning("EO feed failed: stage=%s type=%s",stage,kind)
                self.assets=[]
                await self.close()

    async def candles(self, asset_id, timeframe=60):
        if timeframe not in (60,300,900): raise ValueError("Unsupported timeframe")
        async with self.lock:
            if not self.client or not self.client.client.connected or not self.assets:
                raise RuntimeError("Market feed is offline")
            if asset_id not in {a["id"] for a in self.assets if a["active"]}:
                raise ValueError("Unknown or closed asset")
            key=(asset_id,timeframe)
            cached=self.cache.get(key)
            if cached and time.monotonic()-cached[0]<50:
                return cached[1]
            # Direct history request avoids upstream's fixed 5-second polling
            # per timeframe. A unique future prevents stale response races.
            ws=self.client.client
            ns=str(uuid4())
            future=asyncio.get_running_loop().create_future()
            ws.pending_responses[ns]=future
            end=int(time.time())
            payload={"action":"assetHistoryCandles",
                     "message":{"assetid":asset_id,"periods":[[end-timeframe*100,end]],
                                "timeframes":[timeframe]},
                     "ns":ns,"token":self.client.token}
            try:
                await ws.send(json.dumps(payload))
                response=await asyncio.wait_for(future,timeout=9)
                if isinstance(response,str): response=json.loads(response)
                if not isinstance(response,dict):
                    raise ValueError("Unexpected candle payload")
                await self.client.update_candle_cache(response,asset_id,timeframe)
            finally:
                ws.pending_responses.pop(ns,None)

            candles=self.client.candle_cache.get(asset_id,{}).get(timeframe,{}).get("candles",[])
            rows=[]
            for r in candles:
                try:
                    t=pd.Timestamp(r["time"])
                    t=t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
                    v={k:float(r[k]) for k in ("open","high","low","close")}
                    if not all(math.isfinite(x) for x in v.values()):continue
                    if v["low"]<=min(v["open"],v["close"])<=max(v["open"],v["close"])<=v["high"]:
                        rows.append({"time":int(t.timestamp()),**v})
                except (ValueError,TypeError,KeyError):
                    continue
            rows=sorted({r["time"]:r for r in rows}.values(),key=lambda r:r["time"])[-120:]
            self.cache[key]=(time.monotonic(),rows)
            return rows
