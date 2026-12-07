"""Run integration tests (actual 150M, HTTP, two sides, auth, persistence, both loaders)."""
import argparse
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request,urlopen

import chess
from server import App, FrozenPolicy, Server, Store

KEY='temporary_local_smoke_key_1234567890'
CASES=('', 'd2d4 d7d5 c2c4 e7e6 b1c3 g8f6', 'e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6')
def predictions(policy):
    out=[]
    for line in CASES:
        b=chess.Board()
        for u in line.split(): b.push_uci(u)
        pred=policy.predict(b)
        out.append(pred.moves)
    return out

def raw_reference(root):
    import torch
    from chessds_dsc import DSC
    from assets import verify
    torch.set_num_threads(1); torch.set_num_interop_threads(1)
    print(json.dumps(predictions(DSC.load(checkpoint_path=verify(root),device='cpu',local_files_only=True))))

def run(root,skip_equivalence):
    expected=None
    if not skip_equivalence:
        expected=json.loads(subprocess.check_output([sys.executable,__file__,'--reference','--assets',str(root)]))
    policy=FrozenPolicy(root,1)
    if expected is not None: assert expected==predictions(policy.model), 'exact legal probabilities differed'
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'game.sqlite3'
        def launch():
            s=Server(('127.0.0.1',0),App(Store(path,3,86400),policy,KEY))
            thread=threading.Thread(target=s.serve_forever); thread.start()
            return s,thread
        srv,thread=launch()
        def request(route,body=None,token=None,status=200):
            headers={'Content-Type':'application/json'}
            if token: headers['Authorization']='Bearer '+token
            url=f'http://127.0.0.1:{srv.server_port}'+route
            try:
                resp=urlopen(Request(url,data=json.dumps(body).encode() if body is not None else None,headers=headers),timeout=15)
            except HTTPError as e: resp=e
            with resp:
                assert resp.status==status,(route,resp.status,resp.read())
                return json.load(resp)
        def stop():
            srv.shutdown(); srv.server_close(); thread.join()
        try:
            assert request('/readyz')['model']=='chessds-dsc-150m-v1'
            assert request('/v1/model')['attribution']['weights_modified'] is False
            request('/analyze',{'fen':chess.STARTING_FEN},status=400)
            request('/analyze',status=405)
            request('/v1/games',{'human_color':'white'},status=401)
            w=request('/v1/games',{'human_color':'white'},KEY,201)
            assert w['history']==[] and 'e2e4' in w['legal_moves']
            wb=request('/v1/games',{'human_color':'black'},KEY,201)
            assert len(wb['history'])==1 and wb['turn']=='black'
            bp='/v1/games/'+wb['id']
            played=request(bp+'/moves',{'move':wb['legal_moves'][0],'revision':0},wb['game_token'])
            assert len(played['history'])==3 and played['turn']=='black'
            p='/v1/games/'+w['id']; token=w['game_token']
            request(p,status=404); request(p,token=KEY,status=404)
            request('/analyze',{'game_id':w['id']},token,409)
            request('/analyze',{'game_id':w['id']},KEY,404)
            request(p+'/moves',{'move':'e2e5','revision':0},token,422)
            assert request(p+'/moves',{'move':'a1a1','revision':0},token,400)['error']=='invalid_uci_move'
            next_=request(p+'/moves',{'move':'e2e4','revision':0},token)
            board=chess.Board()
            for u in next_['history']: board.push_uci(u)
            assert len(next_['history'])==2 and next_['fen']==board.fen()==request(p,token=token)['fen']
            request(p+'/moves',{'move':'d2d4','revision':0},token,409)
        finally: stop()
        srv,thread=launch()
        try:
            assert request(p,token=token)['history']==next_['history']
            result=request(p+'/resign',{'revision':1},token)
            assert result['status']=='finished' and result['result']=='0-1'
            review=request('/analyze',{'game_id':w['id']},token)
            assert review['plies']==2 and review['result']=='0-1'
            assert review['statistics']['white']['moves']==1 and review['statistics']['black']['moves']==1
            request(p+'/moves',{'move':'d2d4','revision':2},token,409)
        finally: stop()
    print(json.dumps({'actual_150m_http_smoke':'pass','bitwise_legal_probabilities_checked':0 if expected is None else sum(map(len,expected)),
        'peak_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'memory_status':[l.strip() for l in open('/proc/self/status') if l.startswith(('VmRSS:','RssAnon:','RssFile:'))]},indent=2))

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__); a.add_argument('--assets',type=Path,required=True)
    a.add_argument('--reference',action='store_true'); a.add_argument('--skip-equivalence',action='store_true')
    ns=a.parse_args()
    if ns.reference: raw_reference(ns.assets)
    else: run(ns.assets,ns.skip_equivalence)
