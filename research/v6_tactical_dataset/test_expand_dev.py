import unittest
from research.v6_tactical_dataset.expand_dev import choose,sustained
def row(i,g,tag="observed_material_offer",loss=0):
    return {"id":str(i),"game_id":g,"fen":f"board{i} w - - 0 1","tags":[tag],
            "observed":{"horizons":{"2":{"delta_material_cp":loss},"4":{"delta_material_cp":loss},"8":{"delta_material_cp":loss}}},
            "alternatives":[]}
class ExpansionTests(unittest.TestCase):
    def test_strong_deficits_rank_first(self):
        weak=row(1,"a");strong=row(2,"a",loss=-300)
        self.assertEqual(sustained(strong),3)
        panel,_=choose([weak,strong],[],1,1)
        self.assertEqual(panel[0]["id"],"2")
    def test_exclude_prior_and_limit_per_game(self):
        old=row(1,"a")
        panel,_=choose([old,row(2,"a"),row(3,"a"),row(4,"b")],[old],5,1)
        self.assertEqual(len(panel),2)
        self.assertNotIn("1",{x["id"] for x in panel})
        self.assertEqual({x["game_id"] for x in panel},{"a","b"})
if __name__=="__main__":unittest.main()
