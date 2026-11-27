import tempfile
import unittest
from src.research import Journal
class ClosedCandleResearchTests(unittest.TestCase):
    def test_paper_baseline_ignores_forming_bar(self):
        with tempfile.TemporaryDirectory() as p:
            j=Journal(p+"/test.sqlite")
            rows=[dict(time=i*5,open=100+i,high=102+i,low=99+i,close=101+i) for i in range(32)]
            j.observe(1,5,rows,{},90,now=151)
            self.assertEqual(j.summary(1)["pending"],1)
            j.observe(1,5,rows,{},90,now=160)
            self.assertEqual(j.summary(1)["matches"],1)
