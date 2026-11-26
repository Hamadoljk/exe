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
        self.watched_asset=None
        self.subscribed_asset=None
        self.live_cache={}
        self.live_received_at={}
        self.live_subscription_error=None

    async def close(self):
        client=self.client
        self.client=None
        self.subscribed_asset=None
        self.live_cache.clear()
        self.live_received_at.clear()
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
        if timeframe not in (5,60,300,900,1800,3600,14400,86400):
            raise ValueError("Unsupported timeframe")
        try:
            await asyncio.wait_for(self.lock.acquire(),timeout=2.5)
        except asyncio.TimeoutError:
            cached=self.cache.get((asset_id,timeframe))
            if cached:
                return cached[1]
            raise TimeoutError("Market connection busy")
        try:
            if not self.client or not self.client.client.connected or not self.assets:
                raise RuntimeError("Market feed is offline")
            if asset_id not in {a["id"] for a in self.assets if a["active"]}:
                raise ValueError("Unknown or closed asset")
            key=(asset_id,timeframe)
            cached=self.cache.get(key)
            ttl=7 if asset_id==self.watched_asset and timeframe==60 else 50
            if cached and time.monotonic()-cached[0]<ttl:
                return cached[1]
            # Direct history request avoids upstream's fixed 5-second polling
            # per timeframe. A unique future prevents stale response races.
            ws=self.client.client
            ns=str(uuid4())
            future=asyncio.get_running_loop().create_future()
            ws.pending_responses[ns]=future
            end=int(time.time())
            payload={"action":"assetHistoryCandles",
                     "message":{"assetid":asset_id,"periods":[[end-timeframe*(420 if timeframe==5 else 100),end]],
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
            rows=sorted({r["time"]:r for r in rows}.values(),key=lambda r:r["time"])[-(450 if timeframe==5 else 120):]
            # Limit upstream cache growth; keep enough actual 5s bars for aggregation.
            store=self.client.candle_cache.get(asset_id,{}).get(timeframe,{})
            if store.get("candles"):store["candles"]=store["candles"][-(900 if timeframe==5 else 240):]
            self.cache[key]=(time.monotonic(),rows)
            return rows
        finally:
            self.lock.release()


    async def watch_asset(self, asset_id: int):
        """Subscribe to selected asset only. Never subscribe to trade actions."""
        asset_id = int(asset_id)
        self.watched_asset=asset_id
        async with self.lock:
            if (not self.client or not self.client.client.connected
                    or asset_id not in {a["id"] for a in self.assets if a["active"]}):
                return False
            if self.subscribed_asset==asset_id:
                return True
            ws=self.client.client
            old=self.subscribed_asset
            if old is not None and old!=asset_id:
                try:
                    await ws.send(json.dumps({"action":"unsubscribeCandles",
                                             "message":{"assets":[old]},
                                             "ns":str(uuid4()),"token":self.client.token}))
                except Exception:
                    pass
            try:
                await ws.send(json.dumps({"action":"subscribeCandles",
                                         "message":{"assets":[{"id":asset_id,"timeframes":[60,300,900]}]},
                                         "ns":str(uuid4()),"token":self.client.token}))
                self.subscribed_asset=asset_id
                self.live_subscription_error=None
                return True
            except Exception as exc:
                self.live_subscription_error=type(exc).__name__
                self.subscribed_asset=None
                return False

    def ingest_live_messages(self):
        """Drain streamed EO candles, validating OHLC and timestamps.
        Runs without a network call. A packet arrival, not a timer, determines
        when prices change. Does not invent ticks.
        """
        if not self.client or not self.client.client.connected:
            return 0
        ws=self.client.client
        count=0
        for _ in range(min(len(ws.candle_queue),250)):
            packet=ws.candle_queue.popleft()
            if not isinstance(packet,dict):
                continue
            message=packet.get("message") or {}
            try:
                asset_id=int(message.get("assetId",message.get("assetid",0)))
                tf=int(message.get("tf",message.get("timeframe",60)))
            except (ValueError,TypeError):
                continue
            if tf not in (60,300,900):
                continue
            if asset_id!=self.watched_asset:
                continue
            raw=message.get("candles",[])
            if not isinstance(raw,list):
                continue
            for item in raw[-15:]:
                try:
                    if isinstance(item,dict):
                        stamp=item.get("t",item.get("time"))
                        values=item.get("v")
                        if values is None:
                            values=[item[k] for k in ("open","high","low","close")]
                    elif isinstance(item,(list,tuple)) and len(item)>=2:
                        stamp=item[0]
                        values=item[1]
                    else:
                        continue
                    if not isinstance(values,(list,tuple)) or len(values)<4:
                        continue
                    t=float(stamp)
                    if t>1e11:t/=1000
                    if abs(t-time.time())>tf*15:
                        continue
                    o,h,l,c=[float(v) for v in values[:4]]
                    if not all(math.isfinite(v) for v in (o,h,l,c)):
                        continue
                    if l>min(o,c) or h<max(o,c):
                        continue
                    row={"time":int(t//tf)*tf,"open":o,"high":h,"low":l,"close":c}
                    k=(asset_id,tf)
                    previous=self.live_cache.get(k)
                    if previous and previous["time"]==row["time"]:
                        row["open"]=previous["open"]
                        row["high"]=max(previous["high"],h)
                        row["low"]=min(previous["low"],l)
                    self.live_cache[k]=row
                    self.live_received_at[k]=time.time()
                    count+=1
                except (ValueError,TypeError,KeyError):
                    continue
        return count

    def live_snapshot(self, asset_id:int, timeframe:int):
        key=(int(asset_id),int(timeframe))
        row=self.live_cache.get(key)
        received=self.live_received_at.get(key)
        fresh=bool(row and received and time.time()-received<16)
        return {"fresh":fresh,"candle":dict(row) if fresh else None,
                "received_at":received if fresh else None,
                "source":"websocket" if fresh else "waiting"}
