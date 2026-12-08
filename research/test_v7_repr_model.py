import argparse
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import torch

from research.v7_repr_model import run, transform, shuffled_ids

class RepresentationTest(unittest.TestCase):
    def test_scramble_leaves_current_and_padding_unchanged(self):
        x=torch.arange(16).reshape(2,8,1).float()
        mask=torch.tensor([[False,False,True,True,True,True,True,True],[True]*8])
        remixed,m=transform(x,mask,'scrambled')
        self.assertTrue(torch.equal(m,mask))
        self.assertTrue(torch.equal(x[:,-1],remixed[:,-1]))
        self.assertTrue(torch.equal(x[~m],remixed[~m]))
        for i in range(len(x)):
            self.assertTrue(torch.equal(x[i][m[i]].sort(0).values,remixed[i][m[i]].sort(0).values))
    def test_shuffle_by_game_actor(self):
        x=dict(id=torch.tensor([1,1,2,2,1,1,2,2]),game=np.repeat(np.arange(4).astype(str),2),
               stratum=np.repeat('common',8))
        shuffled,_,n=shuffled_ids(x)
        self.assertEqual(n,4)
        self.assertTrue(torch.equal(x['id'].sort().values,shuffled.sort().values))
        self.assertTrue((shuffled[::2]==shuffled[1::2]).all())
    def test_real_fit_and_stable_rows(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);rng=np.random.default_rng(42)
            for i,name in enumerate(('train','dev','screen')):
                h=rng.normal(size=(28,8,7)).astype('f')
                u=np.ones((28,8),dtype=bool)
                actors=np.repeat(['Tal','Control'],14); y=rng.normal(size=(28,3,3)).astype('f')
                f=p/f'{name}.npz'
                np.savez(f,history=h,history_mask=u,target=y,target_mask=np.isfinite(y),
                         player=actors,game=np.repeat(np.arange(i*10,i*10+7).astype(str),4),
                         ply=np.arange(28),stratum=np.repeat('common',28),confound=h[:,-1,:2])
            run(argparse.Namespace(train=p/'train.npz',dev=p/'dev.npz',screen=p/'screen.npz',out=p/'out',
                      threads=1,epochs=1,head_epochs=1,width=8,global_only=False))
            rep=json.loads((p/'out/report.json').read_text())
            self.assertEqual(rep['data']['screen']['rows'],28)
            self.assertEqual(set(rep['analyses']),{'ordered','snapshot','scrambled'})
            with np.load(p/'out/ordered.screen.representation.npz') as z:
                self.assertEqual(z['embedding'].shape,(28,8))
                self.assertTrue(np.array_equal(z['ply'],np.arange(28)))

if __name__=='__main__': unittest.main()
