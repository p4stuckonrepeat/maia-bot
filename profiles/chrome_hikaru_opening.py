"""Research-only historical opening candidate for disclosed computer opponent.
Not integrated/deployed. Stock path untouched for all other requests."""
import json,hashlib, pathlib
from functools import lru_cache
import chess
from profiles.players import book_key,repertoire,opening_weights
FILE=pathlib.Path(__file__).with_name('hikaru-modern-book.json')
MAX_PLY=24
VERSION='chrome-hikaru-opening-research-v1'
def hashkey(k):return hashlib.sha256(k.encode()).hexdigest()
@lru_cache(maxsize=1)
def load():
 x=json.loads(FILE.read_text());assert x['version']==VERSION
 return x['entries']
def stock(profile,b,ms,previous=None):
 old=repertoire(profile,b)
 return None if old is None else dict(count=old[0],weights=opening_weights(b,ms,old[1],previous),source='stock')
def modern_at(entries,b):
 if b.ply()>=MAX_PLY or b.is_check():return None
 k=book_key(b);e=entries.get(k)
 if e is None:return None
 if e['key_hash']!=hashkey(k):raise ValueError('key hash mismatch')
 if not set(e['prob']).issubset({m.uci() for m in b.legal_moves}):raise ValueError('illegal historical support')
 if e['games']<10 or e['dates']<3 or any(v['games']<4 or v['dates']<2 for v in e['support'].values()):raise ValueError('insufficient historical support')
 return e
def prefix_reachable(profile,b,entries):
 """For a novel branch, all prior own choices must be supported historically."""
 replay=b.root();own=b.turn;legacy=True
 for m in b.move_stack:
  if m not in replay.legal_moves: return False
  if replay.turn==own:
   k=book_key(replay);stock_local=profile['book'].get(k) if legacy else None
   if stock_local is None:legacy=False
   e=modern_at(entries,replay)
   if stock_local is not None:
    support=set(stock_local[1])| (set(e['prob']) if e else set())
   elif e and len(e['prob'])>=2:
    support=set(e['prob'])
   else:return False
   if m.uci() not in support:return False
  replay.push(m)
 return replay.fen()==b.fen()
def choose(profile,b,ms,*,personality='hiraku',mode='bullet',base=60,increment=0,extension=False,practice=False,previous=None,entries=None):
 """Return exact scoped book weights/count/source or None for Toby fallback."""
 old=stock(profile,b,ms,previous)
 if not (extension is True and practice is False and personality in ('hiraku','hikaru') and mode=='bullet' and base==60 and increment==0 and b.ply()<MAX_PLY and b.is_valid() and not b.chess960 and b.root().fen()==chess.STARTING_FEN):
  return old
 e=modern_at(load() if entries is None else entries,b)
 if e is None:return old
 modern=e['prob']
 if old is not None:
  w=old['weights'];s=sum(w)
  if s<=0:return old
  mixed=[.4*v+.6*s*modern.get(m.uci(),0.) for m,v in zip(ms,w)]
  assert all(new>0 for new,v in zip(mixed,w) if v>0)
  return dict(count=old['count'],weights=mixed,source='mixed',modern_games=e['games'])
 if len(modern)<2 or not prefix_reachable(profile,b,load() if entries is None else entries):
  return None
 w=opening_weights(b,ms,modern,previous)
 if sum(w)<=0:return None
 return dict(count=e['games'],weights=w,source='new',modern_games=e['games'])
