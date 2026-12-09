import unittest
from research.v6_independent.tactical_learning import Groups,targets,metrics,hashfold
class TestTacticalLearning(unittest.TestCase):
    def test_group_transitive(self):
        g=Groups();g.union("game:a","board:x");g.union("board:x","site:z")
        self.assertEqual(g.root("game:a"),g.root("site:z"))
        self.assertEqual(hashfold(g.root("game:a")),hashfold(g.root("site:z")))
    def test_unknown_not_negative(self):
        self.assertEqual(targets(dict(quality="uncertain",stable_material_loss_h6=False,label="uncertain",compensation_h6=False)),{})
    def test_strict_risk(self):
        self.assertEqual(targets(dict(quality="refuted",stable_material_loss_h6=True,label="refuted_material_risk",compensation_h6=False)),{"viability":0,"compensation_h6":0})
        self.assertEqual(targets(dict(quality="viable",stable_material_loss_h6=True,label="viable_material_risk",compensation_h6=True)),{"viability":1,"compensation_h6":1})
    def test_ties(self):
        self.assertEqual(metrics([1,1],[0,1])["auroc"],.5)
        self.assertEqual(metrics([1,1],[0,1])["ap"],.5)
if __name__=="__main__":unittest.main()
