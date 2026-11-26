import time
import unittest
from unittest.mock import patch
import dashboard.app as d
from src.ai import record_status,provider_diagnostics

class CacheAndProviderTests(unittest.TestCase):
    def test_raw_cache_available_without_indicator_result(self):
        asset=987123
        now=int(time.time()//60)*60
        rows=[{"time":now-60,"open":1,"high":2,"low":.5,"close":1.5}]
        with patch.dict(d.market.cache,{(asset,60):(0,rows)}):
            got=d.chart_snapshot(asset)
            self.assertEqual(got["candles"],rows)
            self.assertEqual(got["asset_id"],asset)
    def test_diagnostics_are_status_only(self):
        record_status("groq","http_401")
        self.assertEqual(provider_diagnostics()["groq"]["status"],"http_401")
        self.assertNotIn("key",provider_diagnostics()["groq"])
