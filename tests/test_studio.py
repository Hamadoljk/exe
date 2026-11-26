import os
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from dashboard.app import app, descriptive, DESK_FRAMES

class StudioTests(unittest.TestCase):
    def test_all_documented_intervals(self):
        self.assertEqual(DESK_FRAMES,(5,60,300,900,1800,3600,14400,86400))
        self.assertEqual(descriptive([],5)["status"],"insufficient")
    def test_closed_candles_only(self):
        now=int(time.time()//5)*5
        rows=[{"time":now-(70-i)*5,"open":100+i*.1,"high":101+i*.1,
               "low":99+i*.1,"close":100.5+i*.1} for i in range(70)]
        rows.append({"time":now,"open":100,"high":200,"low":90,"close":199})
        out=descriptive(rows,5)
        self.assertEqual(out["status"],"available")
        self.assertEqual(out["samples"],70)
        self.assertNotIn("signal",out)
        self.assertLess(out["close"],199)
    def test_models_no_secret_disclosure(self):
        with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"studio-test","EXPERT_OPTION_TOKEN":"",
                                    "EO_AUTHORIZED":"0","GROQ_API_KEY":"private-fake-key",
                                    "GROQ_MODEL":"configured-model"}):
            with TestClient(app,base_url="https://testserver") as c:
                self.assertEqual(c.get("/api/models").status_code,401)
                self.assertEqual(c.post("/login",json={"password":"studio-test"}).status_code,200)
                data=c.get("/api/models")
                self.assertEqual(data.status_code,200)
                self.assertIn("configured-model",data.text)
                self.assertNotIn("private-fake-key",data.text)
                self.assertEqual(c.get("/api/release").json()["signals_enabled"],False)
