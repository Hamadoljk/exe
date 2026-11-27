import time
import unittest
from src.market_scan import scan_snapshot

def fixture(now):
    return [dict(time=now-60*(70-i),open=100+i,high=102+i,low=99+i,close=101+i) for i in range(70)]

def analysis(rows,**kwargs):
    return {"indicators":{"EMA9":165,"EMA21":160,"EMA50":140,"MACD":0.6,"RSI":62,"ATR%":0.4},"trend":"up","regime":"trending","next_candle":{"direction":"up","pattern":"bullish_body"}}

class MarketScanTests(unittest.TestCase):
    def test_scope_and_staleness(self):
        now=60000
        assets=[dict(id=i,name=str(i),active=True,profit=80) for i in range(20)]
        assets.append(dict(id=21,name="closed",active=False,profit=80))
        rows=fixture(now)
        s=scan_snapshot(assets,{(0,60):(0,rows),(1,60):(0,rows[:-10])},analysis,now)
        self.assertEqual(s["total"],20)
        self.assertEqual(len(s["first16"]),16)
        self.assertEqual(s["fresh"],1)
        self.assertEqual(len(s["markets"][0]["strategies"]),7)
        self.assertEqual(s["markets"][1]["status"],"waiting")
    def test_gap_not_analyzed(self):
        now=60000
        rows=fixture(now)
        s=scan_snapshot([dict(id=1,name="sample",active=True,profit=80)],{(1,60):(0,rows[:-2]+rows[-1:])},analysis,now)
        self.assertEqual(s["fresh"],0)
