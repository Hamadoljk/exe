import unittest
import os
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.signals import analyze
from dashboard.app import app
from ExpertOptionsToolsV2.expertoption.asyncronous import ExpertOptionAsync

class Tests(unittest.TestCase):
    def test_constructor(self):
        self.assertIsNotNone(ExpertOptionAsync('test').client)
    def test_empty(self):
        self.assertEqual(analyze([])['signal'], 'WAIT')
    def test_flat(self):
        now = 100000
        rows = [{'time':now-(70-i)*60,'close':1} for i in range(70)]
        self.assertEqual(analyze(rows,now)['indicators']['RSI'],50)
        self.assertEqual(analyze(rows,now)['signal'],'WAIT')
    def test_stale(self):
        self.assertEqual(analyze([{'time':i*60,'close':i} for i in range(70)],100000)['signal'],'WAIT')
    def test_auth(self):
        with patch.dict(os.environ,{'DASHBOARD_PASSWORD':'test-only','EO_AUTHORIZED':'0'}):
            with TestClient(app) as c:
                self.assertEqual(c.get('/health').status_code,200)
                self.assertEqual(c.get('/api/assets').status_code,401)
                self.assertEqual(c.get('/api/assets',auth=('admin','test-only')).json(),[])

if __name__=='__main__':
    unittest.main()
