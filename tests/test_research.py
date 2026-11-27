import os
import tempfile
import unittest
from src.research import Journal

def bars(start,n,tf=60):
    return [{"time":start+i*tf,"open":100,"high":102,"low":99,"close":101} for i in range(n)]

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.j=Journal(os.path.join(self.tmp.name,"test.sqlite"))
    def tearDown(self):
        self.tmp.cleanup()
    def test_record_future_and_settle_once(self):
        now=60000+20
        tech={"signal":"CALL","indicators":{"RSI":61}}
        rows=bars(60000-60*70,70)
        self.j.observe(1,60,rows,tech,80,now=now)
        self.j.observe(1,60,rows,tech,80,now=now)
        report=self.j.summary(1)
        self.assertEqual(report["pending"],1)
        self.assertEqual(report["recent"][0]["target"],60060)
        self.assertIsNone(report["recent"][0]["direction"])
        self.assertIsNone(report["match_rate"])
        target=bars(60060,1)
        self.j.observe(1,60,rows+target,{"signal":"WAIT"},80,now=60119)
        self.assertEqual(self.j.summary(1)["pending"],1)
        self.j.observe(1,60,rows+target,{"signal":"WAIT"},80,now=60120)
        report=self.j.summary(1)
        self.assertEqual(report["matches"],1)
        self.assertEqual(report["pending"],0)
        self.assertFalse(report["validated"])
        self.assertEqual(report["match_rate"],1)
    def test_no_record_on_gap_and_independent_baseline(self):
        rows=bars(60000-60*70,70)
        self.j.observe(2,60,rows[:-2]+rows[-1:],{"signal":"CALL","indicators":{"RSI":60}},80,now=60020)
        self.assertEqual(self.j.summary(2)["pending"],0)
        # The closed-candle-v2 research baseline is intentionally independent
        # of the UI's WAIT signal; contiguous strongly directional bars qualify.
        self.j.observe(2,60,rows,{"signal":"WAIT","indicators":{"RSI":60}},80,now=60020)
        self.assertEqual(self.j.summary(2)["pending"],1)
    def test_independent_baseline_abstains_on_conflicting_bars(self):
        rows=bars(60000-60*70,70)
        for i,r in enumerate(rows):
            if i%2:r["close"]=99
        self.j.observe(2,60,rows,{"signal":"CALL"},80,now=60020)
        self.assertEqual(self.j.summary(2)["pending"],0)
    def test_missing_data_is_not_loss(self):
        rows=bars(60000-60*70,70)
        self.j.observe(2,60,rows,{"signal":"PUT","indicators":{"RSI":40}},80,now=60020)
        self.j.observe(2,60,[],{"signal":"WAIT"},80,now=60060+86401)
        self.assertEqual(self.j.summary(2)["missing"],1)
        self.assertEqual(self.j.summary(2)["misses"],0)
