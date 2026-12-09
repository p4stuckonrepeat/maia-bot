import unittest
import chess
from unittest.mock import patch
from research.v6_independent.principle_learning import outcomes

class PrincipleTests(unittest.TestCase):
    def row(self):
        return {"actual":"a2a3","alternatives":[{"move":"a2a3","quiet":True,"delta_pressure":0}],
                "observed":{"horizons":{str(n):{"delta_king_pressure":2,"delta_opponent_pressure":-2,"delta_material_cp":-200} for n in (4,8,12,16)}}}
    def test_sustained(self):
        with patch("research.v6_independent.principle_learning.learn.geom",return_value=[0,0,0,.5,0,0]):
            self.assertEqual(outcomes(self.row(),chess.Board()),{"initiative_4_8":1,"quiet_build_4_8":1,"defensive_relief_4_8":1,"material_deficit_4_8":1,"initiative_12_16":1})
    def test_censoring(self):
        r=self.row();del r["observed"]["horizons"]["8"]
        self.assertEqual(outcomes(r,chess.Board()),{})
    def test_material_not_compensation(self):
        r=self.row()
        for v in r["observed"]["horizons"].values():v["delta_king_pressure"]=0
        with patch("research.v6_independent.principle_learning.learn.geom",return_value=[0,0,0,0,0,0]):
            v=outcomes(r,chess.Board());self.assertEqual(v["initiative_4_8"],0);self.assertEqual(v["material_deficit_4_8"],1)
if __name__=="__main__":unittest.main()
