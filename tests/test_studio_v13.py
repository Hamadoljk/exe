import os
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import dashboard.app as d
from src.ai import AIUnavailable

class StudioV13Tests(unittest.TestCase):
    def rows(self,n=90,tf=60):
        end=int(time.time()//tf)*tf
        start=end-n*tf
        return [{"time":start+i*tf,"open":100+i*.02,"high":100.1+i*.02,
                 "low":99.9+i*.02,"close":100.03+i*.02} for i in range(n)]

    def setUp(self):
        self.asset=889901
        self.old_assets=list(d.market.assets)
        d.market.assets=[{"id":self.asset,"name":"V13 Test","active":True,"profit":80}]
        rows=self.rows()
        d.frame_cache[self.asset]={60:{"analysis":d.analyze(rows,timeframe=60),
                                       "candles":rows,"at":time.time()}}

    def tearDown(self):
        d.market.assets=self.old_assets
        d.frame_cache.pop(self.asset,None)

    def test_snapshot_returns_without_ai(self):
        env={"DASHBOARD_PASSWORD":"v13-test","AI_ANALYSIS_ENABLED":"0",
             "EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}
        with patch.object(d.market,"refresh",new=AsyncMock(return_value=None)):
          with patch.dict(os.environ,env,clear=False):
            with TestClient(d.app,base_url="https://testserver") as c:
                self.assertEqual(c.post("/login",json={"password":"v13-test"}).status_code,200)
                r=c.get(f"/api/studio-snapshot/{self.asset}?lang=ar")
                self.assertEqual(r.status_code,200)
                body=r.json()
                self.assertEqual(body["source"],"technical_cache")
                self.assertGreaterEqual(body["usable"],1)
                self.assertIsNotNone(body["chosen"])
                self.assertEqual(body["chosen"]["frame"],60)

    def test_ai_failure_keeps_technical_fallback(self):
        env={"DASHBOARD_PASSWORD":"v13-test","AI_ANALYSIS_ENABLED":"1",
             "GEMINI_API_KEY":"fake","EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}
        async def fail(*args,**kwargs):
            raise AIUnavailable("test")
        with patch.object(d.market,"refresh",new=AsyncMock(return_value=None)),              patch.object(d,"explain",new=fail),              patch.dict(os.environ,env,clear=False):
            with TestClient(d.app,base_url="https://testserver") as c:
                c.post("/login",json={"password":"v13-test"})
                r=c.post(f"/api/studio-ai/{self.asset}",json={"lang":"ar","provider":"auto","preferences":""})
                self.assertEqual(r.status_code,200)
                body=r.json()
                self.assertEqual(body["error"],"ai_unavailable")
                self.assertIsNotNone(body["chosen"])
                self.assertTrue(body["explanation"])

if __name__=="__main__":
    unittest.main()
