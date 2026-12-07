"""Standalone historical opponent. No arbitrary-position endpoint or live-game integration."""
import argparse
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import uuid

import chess

MAX_BODY=2048
MAX_PLY=512
PLAYER_PATH=re.compile(r'/v1/games/([0-9a-f]{32})(?:/(moves|resign))?')
MOVE=re.compile(r'[a-h][1-8][a-h][1-8][qrbn]?')
TOKEN=re.compile(r'[A-Za-z0-9_-]{32,128}')
LOG=logging.getLogger('tal_service')
ATTRIBUTION={'name':'Albert W. Hamood / ChessDS','model':'https://huggingface.co/ChessDS/DSC-150M','license':'https://creativecommons.org/licenses/by/4.0/','weights_modified':False}

class Issue(Exception):
    def __init__(self,status,reason): self.status=status; self.reason=reason

class Store:
    def __init__(self,path,max_games,ttl):
        self.path=path; self.max_games=max_games; self.ttl=ttl
        path.parent.mkdir(parents=True,exist_ok=True)
        with self.open() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS games (
                id TEXT PRIMARY KEY, digest TEXT NOT NULL, human INTEGER NOT NULL,
                moves TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
                note TEXT, updated INTEGER NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS games_updated ON games(updated)')
    @contextmanager
    def open(self):
        db=sqlite3.connect(self.path,timeout=3)
        db.row_factory=sqlite3.Row
        try:
            with db: yield db
        finally: db.close()
    def create(self,key,token,human,moves,status,note):
        now=int(time.time())
        with self.open() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM games WHERE updated < ?', (now-self.ttl,))
            if db.execute('SELECT COUNT(*) FROM games').fetchone()[0]>=self.max_games:
                raise Issue(429,'game_capacity')
            db.execute('INSERT INTO games VALUES(?,?,?,?,?,?,?,?)',
                       (key,digest(token),human,json.dumps(moves),0,status,note,now))
    def get(self,key,token):
        with self.open() as db:
            g=db.execute('SELECT * FROM games WHERE id=? AND updated >= ?', (key,int(time.time())-self.ttl)).fetchone()
        if g is None or not hmac.compare_digest(g['digest'], digest(token)): raise Issue(404,'game_not_found')
        return dict(g)
    def update(self,g,moves,status,note):
        now=int(time.time())
        with self.open() as db:
            cursor=db.execute('''UPDATE games SET moves=?, revision=revision+1, status=?, note=?, updated=?
                                 WHERE id=? AND revision=? AND updated>=?''',
                              (json.dumps(moves),status,note,now,g['id'],g['revision'],now-self.ttl))
            if cursor.rowcount!=1: raise Issue(409,'state_changed')
        return dict(g,moves=json.dumps(moves),revision=g['revision']+1,status=status,note=note,updated=now)

def digest(token): return hashlib.sha256(token.encode('ascii')).hexdigest()
def replay(moves):
    board=chess.Board()
    for u in moves: board.push_uci(u)
    return board

def state(board):
    outcome=board.outcome(claim_draw=False)
    if outcome is not None: return 'finished',outcome.result(),outcome.termination.name.lower()
    if len(board.move_stack)>=MAX_PLY: return 'finished','1/2-1/2','service_ply_limit'
    return 'active',None,None

def view(g):
    moves=json.loads(g['moves']); b=replay(moves)
    note=g['note'] or ''
    result,_,reason=note.partition(':')
    return {'id':g['id'],'human_color':'white' if g['human'] else 'black','revision':g['revision'],
            'status':g['status'],'result':result or None,'reason':reason or None,
            'fen':b.fen(),'history':moves,'turn':'white' if b.turn else 'black',
            'legal_moves': sorted(m.uci() for m in b.legal_moves) if g['status']=='active' and b.turn==g['human'] else []}

def completed_review(g):
    if g['status'] != 'finished':
        raise Issue(409,'game_not_finished')
    b=chess.Board()
    stats={side:{'moves':0,'captures':0,'checks':0,'castles':0,'promotions':0}
           for side in ('white','black')}
    for u in json.loads(g['moves']):
        m=chess.Move.from_uci(u)
        row=stats['white' if b.turn else 'black']
        row['moves']+=1
        row['captures']+=int(b.is_capture(m))
        row['castles']+=int(b.is_castling(m))
        row['promotions']+=int(m.promotion is not None)
        b.push(m)
        row['checks']+=int(b.is_check())
    v=view(g)
    return {'id':g['id'],'result':v['result'],'reason':v['reason'],
            'plies':len(b.move_stack),'statistics':stats,
            'history':v['history'],'final_fen':v['fen'],
            'review_type':'completed_game_statistics'}

class FrozenPolicy:
    def __init__(self,assets,threads):
        import torch
        from chessds_dsc import DSC
        from chessds_dsc.checkpoint import read_config
        from chessds_dsc.model import DSCConfig, DSCModel, TOKEN_DIM, N_SQUARES, _LAST_RANK_START, _PENULTIMATE_RANK_START
        from safetensors.torch import load_file
        from assets import verify
        torch.set_num_threads(threads)
        torch.set_num_interop_threads(1)
        weights=verify(assets)
        config=read_config(weights)
        cfg=DSCConfig.from_dict(config['architecture'])
        with torch.device('meta'):
            net=DSCModel(cfg)
        # Bind official CPU mmap-backed tensors directly; never initialize/copy 603MB of weights.
        net.load_state_dict(load_file(str(weights),device='cpu'),strict=True,assign=True)
        # These deterministic nonpersistent buffers are not in the checkpoint.
        squares=torch.arange(N_SQUARES)
        last=(squares>=_LAST_RANK_START).float().reshape(1,N_SQUARES,1)
        penultimate=(squares>=_PENULTIMATE_RANK_START)&(squares<_LAST_RANK_START)
        net.policy.last_rank=last
        net.policy.promo_pairs=(penultimate.float().reshape(N_SQUARES,1)*last.reshape(1,N_SQUARES)).reshape(1,N_SQUARES,N_SQUARES,1)
        net.token_scale=torch.ones(TOKEN_DIM)
        net.token_scale[-1]=.01
        if not cfg.square_embedding: net.square_emb=torch.zeros(1,cfg.width)
        if any(t.device.type!='cpu' for t in (*net.parameters(),*net.buffers())):
            raise RuntimeError('unbound CPU tensors')
        self.model=DSC(net.eval(),config,torch.device('cpu'))
        if not self.model.uses_history: raise ValueError('checkpoint must accept causal history')
    def __call__(self,b):
        prediction=self.model.predict(b)
        if not prediction.moves: raise RuntimeError('empty policy for nonterminal position')
        return min(prediction.moves,key=lambda u:(-prediction.moves[u],u))

class App:
    def __init__(self,store,policy,creation_token):
        self.store=store; self.policy=policy; self.creation_token=creation_token
        self.inference=threading.BoundedSemaphore(1)
        self.creations=threading.Lock(); self.creation_credit=4.; self.creation_at=time.monotonic()
    def authorized_create(self,token):
        if not token or not hmac.compare_digest(token,self.creation_token):
            raise Issue(401,'creation_token_required')
    def opponent(self,b):
        if not self.inference.acquire(blocking=False): raise Issue(503,'opponent_busy_retry')
        try:
            u=self.policy(b)
            if not isinstance(u,str) or not MOVE.fullmatch(u): raise RuntimeError('invalid opponent move encoding')
            candidate=chess.Move.from_uci(u)
            if candidate not in b.legal_moves: raise RuntimeError('opponent returned illegal move')
            b.push(candidate)
        finally: self.inference.release()
    def create(self,body,token):
        self.authorized_create(token)
        if set(body)!={'human_color'} or body['human_color'] not in ('white','black'):
            raise Issue(400,'human_color_requires_white_or_black')
        with self.creations:
            now=time.monotonic()
            self.creation_credit=min(4.,self.creation_credit+(now-self.creation_at)/5.)
            self.creation_at=now
            if self.creation_credit<1.: raise Issue(429,'creation_rate_limited')
            self.creation_credit-=1.
        human=body['human_color']=='white'; b=chess.Board()
        if not human: self.opponent(b)
        moves=[m.uci() for m in b.move_stack]; status,result,reason=state(b)
        gid=uuid.uuid4().hex; secret=secrets.token_urlsafe(32)
        self.store.create(gid,secret,human,moves,status,f'{result}:{reason}' if result else None)
        return view(self.store.get(gid,secret))|{'game_token':secret}
    def mutate(self,g,body,action):
        allowed={'revision','move'} if action=='moves' else {'revision'}
        if set(body)!=allowed or type(body.get('revision')) is not int:
            raise Issue(400,'expected_revision_and_move' if action=='moves' else 'expected_revision')
        if body['revision']!=g['revision']: raise Issue(409,'state_changed')
        if g['status']!='active': raise Issue(409,'game_finished')
        moves=json.loads(g['moves'])
        if action=='resign':
            result='0-1' if g['human'] else '1-0'
            return view(self.store.update(g,moves,'finished',result+':resigned'))
        raw=body['move']
        if not isinstance(raw,str) or not MOVE.fullmatch(raw): raise Issue(400,'invalid_uci_move')
        b=replay(moves)
        if b.turn!=g['human']: raise Issue(409,'not_human_turn')
        try: m=chess.Move.from_uci(raw)
        except ValueError: raise Issue(400,'invalid_uci_move') from None
        if m not in b.legal_moves: raise Issue(422,'illegal_move')
        b.push(m)
        if state(b)[0]=='active': self.opponent(b)
        status,result,reason=state(b)
        encoded=[m.uci() for m in b.move_stack]
        updated=self.store.update(g,encoded,status,f'{result}:{reason}' if result else None)
        return view(updated)|{'opponent_move':encoded[-1] if len(encoded)==len(moves)+2 else None}

class Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=32
    def __init__(self,address,app):
        self.app=app
        self.slots=threading.BoundedSemaphore(24)
        super().__init__(address,Handler)
    def get_request(self):
        conn,address=super().get_request(); conn.settimeout(12)
        return conn,address
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request); return
        try: super().process_request(request,address)
        except BaseException: self.slots.release(); raise
    def process_request_thread(self,*args):
        try: super().process_request_thread(*args)
        finally: self.slots.release()

OPENAPI=json.loads(Path(__file__).with_name('openapi.json').read_text(encoding='utf-8'))

class Handler(BaseHTTPRequestHandler):
    server_version='TalStandalone/1'
    sys_version=''
    def log_message(self,fmt,*args): return  # Do not log paths/headers/tokens.
    def write_json(self,status,payload):
        encoded=json.dumps(payload,separators=(',',':'),allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(encoded)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Connection','close')
        if status in (429,503): self.send_header('Retry-After','2')
        self.end_headers(); self.wfile.write(encoded)
        self.close_connection=True
    def body(self):
        if self.headers.get('Transfer-Encoding'): raise Issue(400,'chunked_body_not_supported')
        if self.headers.get_content_type()!='application/json': raise Issue(415,'requires_application_json')
        lengths=self.headers.get_all('Content-Length') or []
        if len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0])>5:
            raise Issue(411,'content_length_required')
        size=int(lengths[0])
        if size>MAX_BODY: raise Issue(413,'body_too_large')
        try: b=json.loads(self.rfile.read(size))
        except (ValueError,RecursionError): raise Issue(400,'invalid_json')
        if not isinstance(b,dict): raise Issue(400,'expected_json_object')
        return b
    def token(self):
        header=self.headers.get('Authorization','')
        prefix='Bearer '
        token=header[len(prefix):] if header.startswith(prefix) else ''
        return token if TOKEN.fullmatch(token) else ''
    def dispatch(self,method):
        try:
            app=self.server.app
            if len(self.path)>160: raise Issue(404,'not_found')
            if method=='GET' and self.path=='/':
                return self.write_json(200,{'service':'Tal v4 standalone','status':'ok','health':'/readyz','docs':'/docs','create_game':'POST /v1/games'})
            if method=='GET' and self.path in ('/docs','/openapi.json'):
                return self.write_json(200,OPENAPI)
            if method=='GET' and self.path=='/healthz': return self.write_json(200,{'status':'ok'})
            if method=='GET' and self.path=='/v1/model': return self.write_json(200,{'model':'chessds-dsc-150m-v1','attribution':ATTRIBUTION})
            if method=='GET' and self.path=='/readyz':
                with app.store.open() as db: db.execute('SELECT 1 FROM games LIMIT 1').fetchone()
                return self.write_json(200,{'status':'ready','model':'chessds-dsc-150m-v1'})
            if method=='POST' and self.path=='/v1/games':
                app.authorized_create(self.token())
                return self.write_json(201,app.create(self.body(),self.token()))
            if self.path=='/analyze':
                if method!='POST': raise Issue(405,'use_post_completed_game_id')
                body=self.body()
                if set(body)!={'game_id'} or not isinstance(body['game_id'],str) or not re.fullmatch(r'[0-9a-f]{32}',body['game_id']):
                    raise Issue(400,'completed_game_id_required')
                return self.write_json(200,completed_review(app.store.get(body['game_id'],self.token())))
            match=PLAYER_PATH.fullmatch(self.path)
            if match:
                key,action=match.groups()
                g=app.store.get(key,self.token())
                if method=='GET' and action is None: return self.write_json(200,view(g))
                if method=='POST' and action is not None: return self.write_json(200,app.mutate(g,self.body(),action))
            raise Issue(404,'not_found')
        except Issue as e: self.write_json(e.status,{'error':e.reason})
        except (BrokenPipeError,ConnectionResetError,TimeoutError): pass
        except sqlite3.OperationalError:
            LOG.exception('storage temporarily unavailable')
            self.write_json(503,{'error':'storage_unavailable'})
        except Exception:
            LOG.exception('request processing failed')
            self.write_json(500,{'error':'internal_error'})
    def do_OPTIONS(self):
        method=self.headers.get('Access-Control-Request-Method','').upper()
        headers={h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
        match=PLAYER_PATH.fullmatch(self.path) if len(self.path)<=160 else None
        routes={'/':'GET','/docs':'GET','/openapi.json':'GET','/healthz':'GET','/readyz':'GET','/v1/model':'GET','/v1/games':'POST','/analyze':'POST'}
        allowed=routes.get(self.path) or (('POST' if match.group(2) else 'GET') if match else None)
        if allowed is None: return self.write_json(404,{'error':'not_found'})
        if not self.headers.get('Origin') or method!=allowed or not headers <= {'authorization','content-type'}:
            return self.write_json(400,{'error':'unsupported_preflight'})
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Access-Control-Allow-Methods',allowed+', OPTIONS')
        self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
        self.send_header('Access-Control-Max-Age','120')
        self.send_header('Vary','Access-Control-Request-Method, Access-Control-Request-Headers')
        self.send_header('Connection','close')
        self.end_headers()
        self.close_connection=True
    def do_GET(self): self.dispatch('GET')
    def do_POST(self): self.dispatch('POST')

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--host',default=os.getenv('TAL_HOST','127.0.0.1'))
    a.add_argument('--port',type=int,default=int(os.getenv('PORT','8080')))
    a.add_argument('--assets',type=Path,default=Path(os.getenv('TAL_ASSETS','./tal_assets')))
    a.add_argument('--db',type=Path,default=Path(os.getenv('TAL_DB','./data/tal.sqlite3')))
    a.add_argument('--threads',type=int,choices=(1,2,3,4),default=int(os.getenv('TAL_THREADS','2')))
    a.add_argument('--max-games',type=int,default=int(os.getenv('TAL_MAX_GAMES','1000')))
    a.add_argument('--ttl-days',type=int,default=int(os.getenv('TAL_TTL_DAYS','14')))
    n=a.parse_args(); token=os.getenv('TAL_CREATION_TOKEN','')
    if not TOKEN.fullmatch(token): a.error('TAL_CREATION_TOKEN must be 32–128 URL-safe characters')
    if not 1<=n.max_games<=10000 or not 1<=n.ttl_days<=90: a.error('invalid game/retention bounds')
    logging.basicConfig(level=logging.INFO)
    store=Store(n.db,n.max_games,n.ttl_days*86400)
    policy=FrozenPolicy(n.assets,n.threads)
    # Check actual inference, legal output and checkpoint availability before readiness.
    app=App(store,policy,token); app.opponent(chess.Board())
    with Server((n.host,n.port),app) as server:
        LOG.info('Standalone opponent ready on port %d',server.server_port)
        try: server.serve_forever()
        except KeyboardInterrupt: pass

if __name__=='__main__': main()
