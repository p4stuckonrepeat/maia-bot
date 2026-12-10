import unittest,sys
from types import ModuleType,SimpleNamespace
from unittest.mock import patch
import chess,numpy as np
from pathlib import Path
from research.v13.train_personalized import label,context,encode,sequence_rate,prepare
class V13PersonalizationTests(unittest.TestCase):
 def test_explicit_labels_only(self):
  self.assertEqual(label('Wch-blitz'),'blitz');self.assertEqual(label('URS Cup rapid'),'rapid')
  self.assertIsNone(label('Riga 1960'));self.assertIsNone(label('Rapid / Blitz combined'))
 def test_missing_and_invalid_context_rejected(self):
  for r in ({},{'mode':'unknown'},{'mode':None}):
   with self.assertRaises(ValueError):context(r)
 def test_encoder_keeps_each_rows_actual_mode(self):
  class Net:
   seen=[]
   def _encode(self,p):
    self.seen.append(p.time_control)
    return {'legal_pairs':[('e2e4',0)],'tokens':np.zeros((2,2),dtype=np.float32),'legal':np.ones(2,dtype=bool),'elo_mover':2500,'elo_opp':2500,'tc':{'blitz':1,'rapid':2}[p.time_control],'rsys':0,'venue':0,'hist_count':0}
  net=Net();rows=[{'mode':m,'fen':chess.STARTING_FEN,'history':[],'actual':'e2e4'} for m in ('blitz','rapid')]
  stub=ModuleType('chessds_dsc.predictor');stub.PositionInput=lambda board,time_control:SimpleNamespace(board=board,time_control=time_control)
  with patch.dict(sys.modules,{'chessds_dsc':ModuleType('chessds_dsc'),'chessds_dsc.predictor':stub}):d=encode(net,rows)
  self.assertEqual(net.seen,['blitz','rapid']);self.assertEqual(d['tc'].tolist(),[1,2])
 def test_sustained_windows_require_consecutive_same_game_decisions(self):
  def r(i,g='a'):return {'game':g,'ply':2*i,'actual':'e2e4','policies':{'candidate':{'move':'e2e4'}}}
  self.assertEqual(sequence_rate([r(i) for i in range(9)],7),{'exact':3,'windows':3})
  rows=[r(i) for i in (0,1,2,4,5,6,7,8,9)];self.assertEqual(sequence_rate(rows,7)['windows'],0)
  self.assertEqual(sequence_rate([r(i,'a' if i<4 else 'b') for i in range(9)],7)['windows'],0)
 def test_prepared_data_has_no_game_prefix_or_position_leakage(self):
  train,valid,_=prepare(Path('research/v11/assets/Tal.zip'))
  self.assertTrue(train and valid);self.assertFalse({r['game'] for r in train}&{r['game'] for r in valid})
  self.assertFalse({tuple(r['history'][:24]) for r in train}&{tuple(r['history'][:24]) for r in valid})
  self.assertFalse({' '.join(r['fen'].split()[:4]) for r in train}&{' '.join(r['fen'].split()[:4]) for r in valid})
  for rows in (train,valid):
   self.assertEqual(len(rows)%9,0)
   for i in range(0,len(rows),9):
    block=rows[i:i+9];self.assertEqual(len({r['game'] for r in block}),1);self.assertEqual(len({context(r) for r in block}),1)
    self.assertTrue(all(r['ply']==block[0]['ply']+2*j for j,r in enumerate(block)))
  self.assertNotIn('bullet',{r['mode'] for r in train+valid})
