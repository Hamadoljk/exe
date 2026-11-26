import unittest
from src.intervals import aggregate, parse_selection

class IntervalTests(unittest.TestCase):
    def test_complete_aggregation(self):
        rows=[{"time":t,"open":100+t,"high":102+t,"low":99+t,"close":101+t} for t in (0,5,10,15,20,25)]
        result=aggregate(rows,5,15,30)
        self.assertEqual(len(result),2)
        self.assertEqual(result[0],{"time":0,"open":100,"high":112,"low":99,"close":111})
        self.assertEqual(len(aggregate(rows,5,30,29)),0)
        self.assertEqual(aggregate(rows[:2]+rows[3:],5,30,30),[])
    def test_ai_must_select_available_frame(self):
        self.assertEqual(parse_selection('{"frame":15,"summary":"test"}',{15:1,60:1}),(15,"test"))
        for raw in ('{"frame":900,"summary":"test"}','{"frame":15,"summary":""}','no json','{"frame":true,"summary":"test"}'):
            with self.assertRaises(ValueError):parse_selection(raw,{15:1})
