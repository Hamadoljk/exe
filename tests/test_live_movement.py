import time
import unittest
from src.signals import live_movement

class LiveMovementTests(unittest.TestCase):
    def test_forming_green_candle_is_up_even_if_prior_trend_was_down(self):
        now=1000
        rows=[
            {"time":840,"open":100,"high":101,"low":98,"close":99},
            {"time":900,"open":99,"high":100,"low":97,"close":98},
            {"time":960,"open":98,"high":100,"low":97.8,"close":99.5},
        ]
        out=live_movement(rows,timeframe=60,now=1000)
        self.assertTrue(out["forming"])
        self.assertEqual(out["direction"],"up")

    def test_closed_red_candle_is_down(self):
        rows=[
            {"time":780,"open":100,"high":101,"low":99,"close":100.5},
            {"time":840,"open":100.5,"high":101,"low":99,"close":99.5},
        ]
        out=live_movement(rows,timeframe=60,now=920)
        self.assertFalse(out["forming"])
        self.assertEqual(out["direction"],"down")

    def test_tiny_noise_is_flat(self):
        rows=[{"time":960,"open":100,"high":101,"low":99,"close":100.000000001}]
        out=live_movement(rows,timeframe=60,now=1000)
        self.assertEqual(out["direction"],"flat")
