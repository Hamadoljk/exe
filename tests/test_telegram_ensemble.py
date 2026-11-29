import json
import os
import unittest
from unittest.mock import patch
from src.telegram_ensemble import (
    configured_models, consensus, format_multi, _extract_json, multi_review,
    safe_snapshot, _models, _window,
)

GOOD = {"trend":"UP", "candle":"BULLISH", "regime":"TREND",
        "reason":"الاتجاه تاريخياً صاعد والمؤشرات متفقة", "risk":"الشمعة القادمة غير مضمونة"}
BAD = {"trend":"DOWN", "candle":"BEARISH", "regime":"TREND",
       "reason":"الشموع الأخيرة تظهر ضعفاً", "risk":"التذبذب قد يغير المسار"}

class ParseReviewTests(unittest.TestCase):
    def test_reject_invalid_or_incomplete_json(self):
        for raw in ("bad", '{"trend":"BUY","candle":"BULLISH","regime":"TREND","reason":"x","risk":"y"}',
                    '{"trend":"UP","candle":"BULLISH","regime":"TREND"}'):
            with self.assertRaises(ValueError):
                _extract_json(raw)
        self.assertEqual(_extract_json(json.dumps(GOOD))["trend"],"UP")

    def test_consensus_cannot_override_no_trade(self):
        items=[dict(status="ok",provider=p,review=GOOD,model="model") for p in ("groq","gemini")]
        no_trade=dict(status="NO TRADING",direction="UP",mode="lo")
        self.assertEqual(consensus(no_trade,items,2)["status"],"NO TRADING")
        observed=dict(status="OBSERVE",direction="UP",mode="lo")
        self.assertEqual(consensus(observed,items,2)["status"],"OBSERVE")
        self.assertEqual(consensus(observed,items[:1],1)["status"],"NO TRADING")
        self.assertEqual(consensus(observed,[items[0],dict(status="ok",provider="gemini",review=BAD,model="m")],2)["status"],"NO TRADING")
        self.assertIn("NO TRADING",format_multi(consensus(no_trade,items,2)))

    def test_model_allowlist_and_skip_paid(self):
        settings={"AI_ANALYSIS_ENABLED":"1","GROQ_API_KEY":"secret","GROQ_MODEL":"llama-4-test",
                  "GEMINI_API_KEY":"secret","GEMINI_MODEL":"gemini-flash",
                  "OPENCODE_API_KEY":"secret","OPENCODE_MODEL":"paid-zen",
                  "TELEGRAM_AI_GROQ_MODELS":"model-A,model-B,model-C","TELEGRAM_AI_MAX_CALLS":"5"}
        with patch.dict(os.environ,settings,clear=True):
            specs=configured_models()
            self.assertEqual(specs,[("groq","model-A"),("groq","model-B"),("gemini","gemini-flash")])
            self.assertNotIn(("opencode","paid-zen"),specs)
        self.assertEqual(_models("groq","X","!bad"),[])

    def test_snapshot_bounded_and_no_credentials(self):
        data={"status":"OBSERVE","frame":60,"direction":"UP",
              "frames":[{"frame":60,"recent_ohlc":[{"time":i} for i in range(20)]}]}
        snapshot=safe_snapshot({"name":"EUR/USD","token":"should-not-be-sent"},data)
        self.assertEqual(len(snapshot["frames"][0]["recent_completed_ohlc"]),8)
        self.assertNotIn("token",json.dumps(snapshot))

class AsyncReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        _window.clear()

    async def test_two_providers_agree(self):
        cfg={"AI_ANALYSIS_ENABLED":"1","GROQ_API_KEY":"dummy","GROQ_MODEL":"valid-groq",
             "GEMINI_API_KEY":"dummy","GEMINI_MODEL":"valid-gemini",
             "TELEGRAM_AI_MAX_CALLS":"2","TELEGRAM_AI_DAILY_CALL_LIMIT":"10"}
        async def fake(client,p,m,prompt):
            self.assertIn("completed",prompt)
            return GOOD
        with patch.dict(os.environ,cfg,clear=True):
            result=await multi_review({"name":"Market"},dict(status="OBSERVE",direction="UP",mode="lo",frame=60,frames=[]),client=object(),invoke=fake)
        self.assertEqual(result["status"],"OBSERVE")
        self.assertEqual(result["count"],2)
        self.assertEqual(result["attempted"],2)

    async def test_quota_and_no_data(self):
        cfg={"AI_ANALYSIS_ENABLED":"1","GROQ_API_KEY":"dummy","GROQ_MODEL":"valid-groq",
             "TELEGRAM_AI_DAILY_CALL_LIMIT":"0"}
        with patch.dict(os.environ,cfg,clear=True):
            missing=await multi_review({"name":"Market"},dict(status="NO TRADING",frame=None,direction="WAIT"))
            self.assertEqual(missing["status"],"NO TRADING")
            blocked=await multi_review({"name":"Market"},dict(status="OBSERVE",frame=60,direction="UP"))
            self.assertTrue(blocked.get("quota_exhausted"))
