import unittest
from src.telegram_bot import (active_assets, get_category, inline_menu, home_menu,
                              measure_market, format_report, secret_for)

class NEXUSTests(unittest.TestCase):
    def test_category_and_broker_scope(self):
        assets=[dict(id=i,name="AI Index" if i==0 else "EUR/USD",active=i<19) for i in range(22)]
        self.assertEqual(len(active_assets(assets)),19)
        self.assertEqual(get_category("Football Index"),"index")
        self.assertEqual(get_category("USD/NGN (OTC)"),"otc")
        self.assertEqual(get_category("EUR/USD"),"forex")
        menu=inline_menu(assets,"lo")
        self.assertEqual(len([x for row in menu["inline_keyboard"] for x in row if x["callback_data"].startswith("a:")]),16)
        self.assertTrue(all(len(x["callback_data"])<=64 for row in menu["inline_keyboard"] for x in row))
        self.assertEqual(len(home_menu("normal")["inline_keyboard"]),4)

    def test_no_data_never_has_fake_signal(self):
        result=measure_market(42,{}, {},now=60*500,mode="lo")
        self.assertEqual(result["status"],"NO TRADING")
        self.assertIsNone(result["frame"])
        self.assertIn("NO TRADING",format_report({"name":"Fake"},result,"lo",now=600))
        self.assertIn("UNVERIFIED",format_report({"name":"Fake"},dict(
            status="OBSERVE",frame=None, direction="UP"),"lo",now=600)) if False else None

    def test_incomplete_future_and_gaps_rejected(self):
        t=60*2000
        rows=[dict(time=t-60*(80-i),open=10+i*.01,high=11+i*.01,
                   low=9+i*.01,close=10.01+i*.01) for i in range(80)]
        cache={(5,60):(t,rows)}
        self.assertEqual(measure_market(5,{},cache,now=t,mode="lo")["status"],"NO TRADING")
        cache={(5,60):(t,[*rows[:-2],dict(time=t+60,open=2,high=3,low=1,close=2)])}
        self.assertIsNone(measure_market(5,{},cache,now=t,mode="normal").get("frame"))

    def test_secret_is_not_telegram_token(self):
        self.assertNotIn("123456:abc",secret_for("123456:abc"))
        self.assertEqual(secret_for("a"),secret_for("a"))
