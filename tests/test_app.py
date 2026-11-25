import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from src.eo_adapter import create_readonly_client
from src.signals import analyze, choose_best
from dashboard.app import app


def candles(prices, now=None, tf=60):
    now=now or time.time()
    base=int(now//tf)*tf-tf*(len(prices)+1)
    return [{"time":base+tf*i,"open":p,"high":p*1.001,"low":p*.999,"close":p}
            for i,p in enumerate(prices)]


class Tests(unittest.TestCase):
    def test_fixed_upstream_constructor(self):
        client=create_readonly_client("dummy","wss://example.org")
        self.assertEqual(client.url,"wss://example.org")
        self.assertIsNotNone(client.client)
        self.assertEqual(client.uid,None)

    def test_empty(self):
        self.assertEqual(analyze([])["signal"],"WAIT")
        self.assertIsNone(choose_best([analyze([])]))

    def test_flat(self):
        rows=candles([100]*80)
        output=analyze(rows)
        self.assertEqual(output["signal"],"WAIT")
        self.assertIn(output["regime"],("quiet","ranging"))

    def test_stale(self):
        rows=candles([100+i for i in range(80)],now=100000)
        self.assertEqual(analyze(rows)["signal"],"WAIT")

    def test_trending(self):
        rows=candles([100+i*.2 for i in range(90)])
        result=analyze(rows)
        self.assertEqual(result["trend"],"up")
        self.assertIn(result["signal"],("CALL","WAIT"))
        self.assertTrue(result["strength"]>0)

    def test_best_timeframe(self):
        options=[analyze([]),analyze(candles([100+i*.1 for i in range(80)]))]
        self.assertEqual(choose_best(options)["timeframe"],60)

    def test_password_only_login(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"fake-testing-password","EXPERT_OPTION_TOKEN":"","EO_AUTHORIZED":"0"}):
            with TestClient(app,base_url="https://testserver") as client:
                self.assertEqual(client.get("/health").status_code,200)
                self.assertEqual(client.get("/api/status").status_code,401)
                self.assertEqual(client.post("/login",json={"password":"wrong"}).status_code,401)
                self.assertEqual(client.post("/login",json={"password":"fake-testing-password"}).status_code,200)
                self.assertEqual(client.get("/api/status").status_code,200)


if __name__=="__main__":
    unittest.main()
