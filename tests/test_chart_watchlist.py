import os
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import dashboard.app as d

class ChartWatchlistTests(unittest.TestCase):
    def test_first_16_open_preserves_order(self):
        source=[{"id":i,"active":i%2==0} for i in range(50)]
        self.assertEqual([a["id"] for a in d.first_open_assets(source)],list(range(0,32,2)))
    def test_chart_with_insufficient_indicator_history(self):
        now=int(time.time()//60)*60
        rows=[{"time":now-60,"open":100,"high":102,"low":99,"close":101}]
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"chart-test","EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}):
            with TestClient(d.app,base_url="https://testserver") as c:
                self.assertEqual(c.post("/login",json={"password":"chart-test"}).status_code,200)
                old=d.market.assets
                d.market.assets=[{"id":87654,"name":"Test","active":True,"profit":80}]
                d.frame_cache[87654]={60:{"analysis":{"signal":"WAIT","indicators":{},"trend":"unknown"},"candles":rows,"at":time.time()}}
                try:
                    response=c.get("/api/chart/87654")
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.json()["candles"],rows)
                    self.assertEqual(response.json()["indicators"],{})
                finally:
                    d.market.assets=old
                    d.frame_cache.pop(87654,None)
    def test_watchlist_auth(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"chart-test","EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}):
            with TestClient(d.app,base_url="https://testserver") as c:
                self.assertEqual(c.get("/api/watchlist").status_code,401)
