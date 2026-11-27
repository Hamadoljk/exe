import os
import tempfile
import unittest
from unittest.mock import patch
from src.demo_tournament import Tournament, candles, consensus, outcome

class TestDemoTournament(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.t=Tournament(self.temp.name+"/demo.sqlite")
        self.env=patch.dict(os.environ,{"GEMINI_API_KEY":"test-key","DEMO_ONLY":"true"})
        self.env.start()
    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()
    def test_complete_only(self):
        row=lambda t:dict(time=t,open=1,high=2,low=1,close=2)
        self.assertEqual([r["time"] for r in candles([row(60),row(120)],179)],[60])
    def test_outcomes(self):
        self.assertEqual(outcome("UP",1,2,80),("WIN",8.0))
        self.assertEqual(outcome("DOWN",1,2,80),("LOSS",-10.0))
        self.assertEqual(outcome("UP",1,1,80),("TIE",0.0))
    def test_consensus(self):
        self.assertEqual(consensus(["UP","UP","UP","ERROR","WAIT"]),"UP")
        self.assertEqual(consensus(["UP","UP","DOWN","ERROR","WAIT"]),"WAIT")
    def test_run_and_persistence(self):
        s=self.t.start({"id":42,"name":"sample"},1000)
        self.assertEqual(s["run"]["end"],87400)
        self.assertEqual(s["leaders"],[])
        self.assertEqual(len(s["bots"]),6)
        self.assertEqual(Tournament(self.t.path).summary()["run"]["id"],s["run"]["id"])
        with self.assertRaises(ValueError):self.t.start({"id":42,"name":"sample"},1001)
    def test_settle_and_rank(self):
        run=self.t.start({"id":42,"name":"sample"},1000)["run"]
        with self.t.db() as con:
            for n,d in (("Gemini","UP"),("Groq","DOWN")):
                con.execute("INSERT INTO demo_observations(run,round,bot,model,target,created,direction,payout,result) VALUES(?,?,?,?,?,?,?,?,?)",(run["id"],1,n,"test",1080,1000,d,80,"PENDING"))
        rows=[dict(time=1080,open=1,close=2)]
        self.t.settle(run,rows,1139)
        self.assertEqual(self.t.summary()["leaders"],[])
        self.t.settle(run,rows,1140)
        self.assertEqual(self.t.summary()["leaders"],["Gemini"])
        self.t.settle(run,rows,87400)
        self.assertEqual(self.t.summary()["run"]["state"],"FINISHED")
        self.assertEqual(self.t.summary()["bots"][0]["pnl"],8.0)
    def test_demo_only(self):
        with patch.dict(os.environ,{"DEMO_ONLY":"false"}):
            with self.assertRaises(ValueError):self.t.start({"id":1,"name":"test"},1000)

    def test_settlement_is_asset_specific(self):
        run=self.t.start({"id":-1,"name":"all"},1000)["run"]
        with self.t.db() as con:
            for n,a in (("Gemini",42),("Groq",43)):
                con.execute("INSERT INTO demo_observations(run,round,bot,model,target,created,direction,payout,result,asset) VALUES(?,?,?,?,?,?,?,?,?,?)",(run["id"],1,n,"test",1080,1000,"UP",80,"PENDING",a))
        self.t.settle(run,[dict(time=1080,open=1,close=2)],1140,42)
        with self.t.db() as con:
            rows={r["bot"]:r["result"] for r in con.execute("SELECT bot,result FROM demo_observations")}
        self.assertEqual(rows,{"Gemini":"WIN","Groq":"PENDING"})

if __name__=="__main__":unittest.main()
