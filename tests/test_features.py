import asyncio
import json
import math
import os
import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from src.ai import _prompt
from src.market import Market
from src.signals import analyze, estimate_next_candle, stability_metric


def rows(start=100.0, step=0.1, n=85, tf=60):
    now=int(time.time()//tf)*tf
    items=[]
    for i in range(n):
        p=start+i*step
        items.append({
            "time":now-(n-i)*tf,
            "open":p,
            "high":p+max(.02,abs(step)*3),
            "low":p-max(.02,abs(step)*3),
            "close":p+step*.2,
        })
    return items


class FeatureTests(unittest.TestCase):
    def test_next_candle_is_tentative(self):
        candles=rows()
        result=analyze(candles,timeframe=60)
        next_bar=result["next_candle"]
        self.assertIn(next_bar["direction"],("up","down","flat"))
        self.assertIn(next_bar["scenario"],("bullish_continuation","bearish_continuation","uncertain"))
        self.assertNotIn("probability",next_bar)
        self.assertIsNotNone(next_bar["expected_range_pct"])

    def test_low_volatility_is_metric_not_win_probability(self):
        steady=analyze(rows(step=.001),timeframe=60)
        volatile=analyze(rows(step=.3),timeframe=60)
        self.assertIsInstance(stability_metric(steady),float)
        self.assertLess(stability_metric(steady),stability_metric(volatile))
        self.assertIsNone(stability_metric({"indicators":{}}))

    def test_live_includes_forming_only_when_requested(self):
        tf=60
        candles=rows()
        last=round(time.time()//60)*60
        forming={"time":last,"open":110,"high":111,"low":109,"close":110.5}
        a=analyze(candles+[forming],timeframe=tf,include_forming=False)
        b=analyze(candles+[forming],timeframe=tf,include_forming=True)
        self.assertEqual(b["samples"],a["samples"]+1)

    def test_websocket_messages_are_grounded(self):
        m=Market()
        m.watched_asset=42
        now=int(time.time()//60)*60
        packet={"action":"candles","message":{"assetId":42,"tf":60,
            "candles":[{"t":now,"v":[100,101,99,100.5]}]}}
        fake=SimpleNamespace(connected=True,candle_queue=deque([packet]))
        m.client=SimpleNamespace(client=fake)
        count=m.ingest_live_messages()
        self.assertEqual(count,1)
        got=m.live_snapshot(42,60)
        self.assertTrue(got["fresh"])
        self.assertEqual(got["candle"]["close"],100.5)

    def test_unsupported_data_not_faked(self):
        m=Market()
        m.watched_asset=42
        now=int(time.time()//60)*60
        fake=SimpleNamespace(connected=True,candle_queue=deque([
            {"action":"candles","message":{"assetId":42,"tf":60,
             "candles":[{"t":now,"v":[100,99,101,100.5]}]}}
        ]))
        m.client=SimpleNamespace(client=fake)
        self.assertEqual(m.ingest_live_messages(),0)
        self.assertFalse(m.live_snapshot(42,60)["fresh"])

    def test_ai_english_prompt_avoids_credentials(self):
        result=analyze(rows(),timeframe=60)
        prompt=_prompt(42,rows(),result,timeframe=300,lang="en")
        self.assertIn("English",prompt)
        self.assertIn("next_candle",prompt)
        self.assertIn('"timeframe_seconds": 300',prompt)
        self.assertNotIn("EXPERT_OPTION_TOKEN",prompt)


if __name__=="__main__":
    unittest.main()
