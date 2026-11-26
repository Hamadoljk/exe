import asyncio
import time
import unittest
from unittest.mock import patch

import dashboard.app as d

class StudioCacheV14Tests(unittest.TestCase):
    def setUp(self):
        self.asset=991401
        self.old_assets=list(d.market.assets)
        self.rows=[]
        end=int(time.time()//60)*60
        start=end-90*60
        for i in range(90):
            p=100+i*.02
            self.rows.append({"time":start+i*60,"open":p,"high":p+.08,"low":p-.08,"close":p+.03})
        d.market.assets=[{"id":self.asset,"name":"Cache Test","active":True,"profit":80}]
        q=d.analyze(self.rows,timeframe=60)
        d.frame_cache[self.asset]={60:{"analysis":q,"candles":self.rows,"at":time.time()}}
        d.studio_cache.pop(self.asset,None)

    def tearDown(self):
        d.market.assets=self.old_assets
        d.frame_cache.pop(self.asset,None)
        d.studio_cache.pop(self.asset,None)

    def test_publish_studio_cache_is_reused(self):
        frames=d.publish_studio_cache(self.asset)
        self.assertTrue(frames)
        cached=d.cached_studio_frames(self.asset)
        self.assertIs(cached,d.studio_cache[self.asset]["frames"])
        self.assertGreaterEqual(len([x for x in cached if x["status"]=="available"]),1)

    def test_snapshot_reads_precomputed_cache(self):
        d.publish_studio_cache(self.asset)
        with patch.object(d,"publish_studio_cache",side_effect=AssertionError("must not rebuild")):
            body=asyncio.run(d.studio_snapshot(self.asset,"ar"))
        self.assertIsNotNone(body["chosen"])
        self.assertEqual(body["source"],"technical_cache")

    def test_live_endpoint_does_not_recalculate_pandas_indicators(self):
        old_status=d.market.status
        d.market.status="connected"
        try:
            with patch.object(d,"analyze",side_effect=AssertionError("live endpoint must use cached analysis")):
                body=d.live(self.asset)
            self.assertEqual(body["asset_id"],self.asset)
            self.assertIsNotNone(body["provisional"])
        finally:
            d.market.status=old_status

if __name__=="__main__":
    unittest.main()
