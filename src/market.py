import asyncio
import os
import time
import math
from ExpertOptionsToolsV2.expertoption.asyncronous import ExpertOptionAsync
from ExpertOptionsToolsV2.constants import SERVERS
import pandas as pd

class Market:
    def __init__(self):
        self.client = None
        self.assets = []
        self.lock = asyncio.Lock()
        self.status = 'offline'
        self.cache = {}

    async def close(self):
        if self.client:
            try:
                await self.client.disconnect()
            finally:
                self.client = None

    async def connect(self):
        token = os.getenv('EXPERT_OPTION_TOKEN')
        if not token or not token.strip():
            self.status = 'missing_token'
            raise RuntimeError('Missing token')
        if os.getenv('EO_AUTHORIZED') != '1':
            self.status = 'configuration_required'
            raise RuntimeError('Configuration required')
        if self.client and getattr(self.client.client, 'connected', False) and self.assets:
            return
        await self.close()
        server = os.getenv('EXPERT_OPTION_SERVER', 'EUROPE')
        if server not in SERVERS:
            raise ValueError('Invalid server')
        self.client = ExpertOptionAsync(token, demo=True, url=SERVERS[server])
        for method in ('debug','info','warning','error'):
            setattr(self.client.logger,method,lambda *args,**kwargs: None)
        # Prevent trade-execution messages in this application.
        original = self.client.client.send
        allowed = {'ping', 'multipleAction', 'userGroup', 'profile', 'assets',
                   'getCurrency', 'getCountries', 'environment',
                   'defaultSubscribeCandles', 'setTimeZone',
                   'getCandlesTimeframes', 'setContext', 'subscribeCandles',
                   'assetHistoryCandles', 'getAssetCandlesTimeframes',
                   'unsubscribeCandles'}
        async def guarded(message):
            import json
            data = json.loads(message)
            def check(item):
                if item.get('action') not in allowed:
                    raise RuntimeError('Disallowed outbound action')
                if item['action'] == 'multipleAction':
                    for action in item.get('message', {}).get('actions', []):
                        check(action)
            check(data)
            await original(message)
        self.client.client.send = guarded
        self.status = 'connecting'
        await asyncio.wait_for(self.client.connect(), timeout=35)
        raw = await asyncio.wait_for(self.client.fetch_assets(), timeout=15)
        self.assets = [{'id': int(a['id']),
                        'name': str(a.get('name') or a.get('symbol') or a['id']),
                        'active': bool(a.get('is_active')),
                        'profit': a.get('profit')}
                       for a in raw if isinstance(a, dict) and 'id' in a]
        if not self.assets:
            raise RuntimeError('No assets returned')
        self.status = 'connected'

    async def refresh(self):
        async with self.lock:
            try:
                await self.connect()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                import logging
                logging.getLogger('uvicorn.error').warning('EO connection stage=%s error_type=%s', self.status, type(e).__name__)
                if self.status not in ('configuration_required','missing_token'):
                    self.status = 'connection_failed'
                await self.close()

    async def candles(self, asset, timeframe=60):
        async with self.lock:
            await self.connect()
            if asset not in {a['id'] for a in self.assets if a['active']}:
                raise ValueError('Unknown or inactive asset')
            cached = self.cache.get((asset,timeframe))
            if cached and time.monotonic() - cached[0] < 20:
                return cached[1]
            df = await asyncio.wait_for(
                self.client.get_candles(asset, timeframe, 0, duration=timeframe*120, count_request=1), 25)
            if not isinstance(df, pd.DataFrame):
                df = pd.DataFrame(df)
            rows = []
            for r in df.to_dict('records'):
                t = pd.Timestamp(r['time'])
                t = t.tz_localize('UTC') if t.tzinfo is None else t.tz_convert('UTC')
                v = {k: float(r[k]) for k in ('open', 'high', 'low', 'close')}
                if all(math.isfinite(n) for n in v.values()) and (
                    v['low'] <= min(v['open'], v['close']) <=
                    max(v['open'], v['close']) <= v['high']):
                    rows.append(dict(time=int(t.timestamp()), **v))
            rows = sorted({r['time']: r for r in rows}.values(),
                          key=lambda r: r['time'])[-150:]
            self.cache[(asset,timeframe)] = (time.monotonic(), rows)
            return rows
