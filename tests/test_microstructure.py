import unittest
from src.microstructure import candle_report
class MicrostructureTests(unittest.TestCase):
    def test_closed_only(self):
        rows=[dict(time=i*5,open=100+i,high=102+i,low=99+i,close=101+i) for i in range(31)]
        r=candle_report(rows,5,now=151)
        self.assertEqual(r["samples"],30)
        self.assertEqual(r["last_closed"],150)
        self.assertEqual(r["direction"],"up")
    def test_gap_rejected(self):
        rows=[dict(time=i*5,open=100,high=102,low=99,close=101) for i in range(30) if i!=25]
        self.assertEqual(candle_report(rows,5,now=150)["status"],"insufficient")
