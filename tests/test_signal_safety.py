import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from src.signals import evaluate_historical_signals
import dashboard.app as dashboard


class SignalSafetyTests(unittest.TestCase):
    def test_directional_signal_is_suppressed(self):
        now=time.time()
        dashboard.results[999999]={"signal":"CALL","direction":"up",
          "reason":"optimistic","timeframe":60,"at":now,
          "next_candle":{"direction":"up","scenario":"bullish_continuation"},
          "indicators":{"RSI":61},"candles":[]}
        try:
            result=dashboard.public_result(999999)
            self.assertEqual(result["signal"],"WAIT")
            self.assertEqual(result["direction"],"flat")
            self.assertFalse(result["validated"])
            self.assertEqual(result["research_signal"],"CALL")
            self.assertEqual(result["next_candle"]["direction"],"flat")
        finally:
            dashboard.results.pop(999999,None)

    def test_walk_forward_never_reports_tradable(self):
        tf=60
        base=int(time.time()//tf)*tf-100*tf
        candles=[]
        for i in range(100):
            close=1.1+.0001*i
            candles.append({"time":base+i*tf,"open":close,
               "high":close+.00015,"low":close-.00015,"close":close})
        result=evaluate_historical_signals(candles,60,86)
        self.assertFalse(result["tradable"])
        self.assertEqual(result["break_even_win_fraction"],round(100/186,4))
        self.assertLessEqual(result["signal_count"],39)

    def test_validation_endpoint_requires_password(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"test-secret","EXPERT_OPTION_TOKEN":"",
                                    "EO_AUTHORIZED":"0"}):
            with TestClient(dashboard.app,base_url="https://testserver") as c:
                self.assertEqual(c.get("/api/validation/4").status_code,401)
                self.assertEqual(c.post("/login",json={"password":"test-secret"}).status_code,200)
                self.assertEqual(c.get("/api/validation/4").status_code,404)


if __name__=="__main__":
    unittest.main()
