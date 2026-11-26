import os
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import dashboard.app as d

class MarketSwitchAnalysisTests(unittest.TestCase):
    def make_rows(self,tf=60,n=90):
        end=int(time.time()//tf)*tf
        start=end-n*tf
        out=[]
        for i in range(n):
            p=100+i*.03
            out.append({"time":start+i*tf,"open":p,"high":p+.08,"low":p-.08,"close":p+.02})
        return out

    def test_review_uses_cache_without_broker_network(self):
        asset=771001
        rows=self.make_rows()
        q=d.analyze(rows,timeframe=60)
        old_assets=list(d.market.assets)
        d.market.assets=[{"id":asset,"name":"Switch Test","active":True,"profit":82}]
        d.frame_cache[asset]={60:{"analysis":q,"candles":rows,"at":time.time()}}
        d.market.candles=AsyncMock(side_effect=AssertionError("studio must not call broker"))
        env={"DASHBOARD_PASSWORD":"switch-test","EXPERT_OPTION_TOKEN":"",
             "EO_AUTHORIZED":"0","AI_ANALYSIS_ENABLED":"0"}
        try:
            old_status=d.market.status
            d.market.status="offline"
            with patch.object(d.market,"refresh",new=AsyncMock(return_value=None)):
              with patch.dict(os.environ,env,clear=False):
                with TestClient(d.app,base_url="https://testserver") as c:
                    self.assertEqual(c.post("/login",json={"password":"switch-test"}).status_code,200)
                    r=c.post(f"/api/studio/{asset}",json={"lang":"ar","provider":"auto","mode":"review"})
                    self.assertEqual(r.status_code,200)
                    body=r.json()
                    self.assertIsNotNone(body["chosen"])
                    self.assertEqual(body["chosen"]["frame"],60)
                    self.assertEqual(body["error"],"ai_unavailable")
            d.market.candles.assert_not_called()
            d.market.status=old_status
        finally:
            d.market.assets=old_assets
            d.frame_cache.pop(asset,None)

    def test_review_two_markets_do_not_share_lock(self):
        now=time.time()
        old_assets=list(d.market.assets)
        try:
            d.market.assets=[
                {"id":771002,"name":"A","active":True,"profit":80},
                {"id":771003,"name":"B","active":True,"profit":80},
            ]
            for asset in (771002,771003):
                rows=self.make_rows()
                d.frame_cache[asset]={60:{"analysis":d.analyze(rows,timeframe=60),"candles":rows,"at":now}}
            env={"DASHBOARD_PASSWORD":"switch-test","EXPERT_OPTION_TOKEN":"",
                 "EO_AUTHORIZED":"0","AI_ANALYSIS_ENABLED":"0"}
            old_status=d.market.status
            d.market.status="offline"
            with patch.object(d.market,"refresh",new=AsyncMock(return_value=None)):
              with patch.dict(os.environ,env,clear=False):
                with TestClient(d.app,base_url="https://testserver") as c:
                    c.post("/login",json={"password":"switch-test"})
                    first=c.post("/api/studio/771002",json={"lang":"ar","provider":"auto","mode":"review"})
                    second=c.post("/api/studio/771003",json={"lang":"ar","provider":"auto","mode":"review"})
                    self.assertEqual(first.status_code,200)
                    self.assertEqual(second.status_code,200)
                    self.assertNotEqual(second.json().get("error"),"busy")
            d.market.status=old_status
        finally:
            d.market.assets=old_assets
            d.frame_cache.pop(771002,None);d.frame_cache.pop(771003,None)
