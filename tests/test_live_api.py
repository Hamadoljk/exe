import importlib
import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

module=importlib.import_module("dashboard.app")


class LiveApiTests(unittest.TestCase):
    def test_stable_market_sorting_and_safe_labels(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"unit-test-only",
                                     "EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}):
            with TestClient(module.app,base_url="https://testserver") as c:
                self.assertEqual(c.post("/login",json={"password":"unit-test-only"}).status_code,200)
                now=time.time()
                old=list(module.market.assets)
                module.market.assets=[
                    {"id":101,"name":"Alpha","profit":80,"active":True},
                    {"id":102,"name":"Beta","profit":70,"active":True},
                ]
                module.frame_cache[101]={60:{"analysis":{
                    "indicators":{"ATR%":.05,"Volatility%":.03},
                    "regime":"quiet","signal":"WAIT","trend":"sideways"},"at":now}}
                module.frame_cache[102]={60:{"analysis":{
                    "indicators":{"ATR%":.8,"Volatility%":.2},
                    "regime":"volatile","signal":"WAIT","trend":"sideways"},"at":now}}
                try:
                    response=c.get("/api/stable")
                    self.assertEqual(response.status_code,200)
                    data=response.json()
                    self.assertEqual(data["ranked"][0]["name"],"Alpha")
                    self.assertEqual(data["ranked"][1]["name"],"Beta")
                    self.assertNotIn("probability",str(data).lower())
                    self.assertIn("not a guarantee",data["warning"].lower())
                finally:
                    module.market.assets=old
                    module.frame_cache.pop(101,None)
                    module.frame_cache.pop(102,None)

    def test_live_candle_does_not_mix_timeframes(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"unit-test-only",
                                     "EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}):
            with TestClient(module.app,base_url="https://testserver") as c:
                self.assertEqual(c.post("/login",json={"password":"unit-test-only"}).status_code,200)
                old=list(module.market.assets)
                module.market.assets=[{"id":75,"name":"Test","profit":80,"active":True}]
                now=time.time()
                tf=300
                base=(int(now)//tf)*tf
                candles=[{"time":base-300*(75-i),"open":100.0,
                          "high":100.1,"low":99.9,"close":100.0} for i in range(75)]
                module.results[75]={"candles":candles,"at":now,"timeframe":300,
                   "signal":"WAIT","indicators":{},"strength":0,"next_candle":{"direction":"flat"}}
                minute=(int(now)//60)*60
                module.market.live_cache[(75,60)]={
                    "time":minute,"open":100.0,"high":100.3,"low":99.8,"close":100.2}
                module.market.live_received_at[(75,60)]=now
                try:
                    response=c.get("/api/live/75")
                    self.assertEqual(response.status_code,200)
                    data=response.json()
                    self.assertEqual(data["timeframe"],300)
                    self.assertFalse(data["stream_fresh"])
                    self.assertEqual(data["candles"][-1]["time"],base-300)
                    self.assertEqual(data["candles"][-1]["time"]%300,0)
                finally:
                    module.market.assets=old
                    module.market.live_cache.pop((75,60),None)
                    module.market.live_received_at.pop((75,60),None)
                    module.results.pop(75,None)


if __name__=="__main__":
    unittest.main()
