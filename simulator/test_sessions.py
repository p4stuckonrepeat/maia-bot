import unittest
from sessions import results


class Sessions(unittest.TestCase):
    def test_empty(self):
        self.assertIsNone(results([])["score_rate"])

    def test_boundaries(self):
        r = results({"session": k, "result": v} for k,v in zip("aaabbb", "WWLLDD"))
        self.assertEqual(r["observed_run_counts"]["L"], {1:2})
        self.assertEqual(r["wdl"], [2,2,2])
        self.assertEqual(r["score_rate"], .5)
        self.assertEqual(r["last_minus_first_score"]["mean"], -.25)

    def test_times(self):
        rows = [dict(start=f"2026-01-01T{h}:00:00Z", end=f"2026-01-01T{h}:10:00Z", result="W")
                for h in ("11","12","14")]
        r = results(rows, 110)
        self.assertEqual(r["games_per_session"]["mean"],1.5)
        self.assertEqual(r["elapsed_minutes"]["max"],70)
        self.assertEqual(r["break_minutes"]["min"],110)
        self.assertEqual(r["score_by_game_number"][2]["n"],1)
        with self.assertRaises(ValueError):
            results(rows[::-1])

    def test_short_and_invalid(self):
        self.assertEqual(results("WD")["score_by_third"],[None]*3)
        for bad in (["X"], [{"start":"12","result":"L"}], [{"session":k,"result":"D"} for k in "aba"]):
            with self.assertRaises(ValueError):
                results(bad)
