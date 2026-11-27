import os, unittest
os.environ["EMPIRE_DB_PATH"]=":memory:"
os.environ["DEMO_ONLY"]="true"
import empire

class EmpireTests(unittest.TestCase):
    def setUp(self):
        empire.db.execute("DELETE FROM observations")
        empire.db.execute("DELETE FROM calls")
        empire.db.execute("UPDATE bots SET enabled=1")
        empire.db.commit()

    def test_future_excluded(self):
        rows=[dict(time=60,open=1,high=2,low=1,close=2),dict(time=120,open=2,high=3,low=2,close=3)]
        self.assertEqual([r["time"] for r in empire.closed_candles(rows,150)],[60])

    def test_prospective_settlement(self):
        asset=dict(id=5,name="test",profit=80)
        empire.record("Gemini",asset,120,"UP",100)
        empire.record("Groq",asset,120,"DOWN",120)
        empire.settle(5,[dict(time=120,open=1,close=2)],190)
        rows=empire.db.execute("SELECT result,pnl FROM observations").fetchall()
        self.assertEqual([tuple(r) for r in rows],[("WIN",8.0)])

    def test_wait_and_missing(self):
        a=dict(id=1,name="x",profit=80)
        empire.record("Gemini",a,120,"WAIT",100)
        empire.record("Gemini",a,120,"UP",100)
        empire.settle(1,[],3800)
        self.assertEqual(empire.db.execute("SELECT result,pnl FROM observations").fetchone()[:],("MISSING",0.0))

    def test_budget(self):
        for i in range(empire.LIMIT): self.assertTrue(empire.budget("Gemini"))
        self.assertFalse(empire.budget("Gemini"))

if __name__=="__main__": unittest.main()
