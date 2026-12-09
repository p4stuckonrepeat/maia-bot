import json
from pathlib import Path
import tempfile
import unittest

import chess

from research.v6_tactical_dataset.annotation_review import LABELS, build, metrics, tabulate, token

class TestAnnotation(unittest.TestCase):
    def row(self):
        b=chess.Board(); b.push_uci("e2e4")
        return {"id":"source_secret","game_id":"game_secret","split":"dev","ply":1,
            "history":["e2e4"],"fen":b.fen(),"side":"black","actual":"e7e5",
            "alternatives":[{"move":"c7c5","rank":9,"model":"secret"}],
            "tags":["secret_score"],"observed":{"continuation":["e7e5","g1f3"]}}
    def test_blind(self):
        with tempfile.TemporaryDirectory(prefix="tal-review-") as d:
            p=Path(d)/"input.jsonl";p.write_text(json.dumps(self.row())+"\n")
            m,x,n=build(p,"seed-on-purpose",{"dev"})
            self.assertEqual((len(m),n),(3,1))
            self.assertEqual(sum("played_continuation" in r for r in x.values()),1)
            self.assertEqual(sum("candidate_uci" in r for r in x.values()),2)
            payload=json.dumps(x)
            for forbidden in ("source_secret","game_secret","secret_score","\"rank\"","\"model\""):
                self.assertNotIn(forbidden,payload)
            self.assertEqual((m,x,n),build(p,"seed-on-purpose",{"dev"}))
    def test_reject_protected(self):
        with tempfile.TemporaryDirectory(prefix="tal-review-") as d:
            p=Path(d)/"input.jsonl"; r=self.row();r["split"]="qualification";p.write_text(json.dumps(r))
            with self.assertRaises(ValueError):build(p,"abc",{"dev"})
            with self.assertRaises(ValueError):build(Path(d)/"reserve.jsonl","abc",{"dev"})
    def test_agreement(self):
        m=metrics(5,2,1,7)
        self.assertAlmostEqual(m["observed_agreement"],12/15)
        self.assertAlmostEqual(m["positive_agreement"],10/13)
        self.assertAlmostEqual(m["negative_agreement"],14/17)
        self.assertIsNone(metrics(9,0,0,0)["cohen_kappa"])
        assignment={str(i):{"mode":"historical","game_id":str(i//2)} for i in range(12)}
        label=LABELS["historical"][0]
        a={(str(i),label):"yes" if i%2 else "no" for i in range(12)}
        b=a.copy();b[("2",label)]="unclear";b[("4",label)]="yes"
        r=tabulate(assignment,a,b,reps=200)["historical"][label]
        self.assertEqual((r["assigned_items"],r["binary_pairs"],len(r["binary_conflicts"])),(12,11,1))
        self.assertEqual(r["per_reviewer_value_counts"]["right"]["unclear"],1)
        self.assertIsNotNone(r["bootstrap_ci95"]["observed_agreement"])
