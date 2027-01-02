"""Research-only validated overlap scope. Never extend originally missing book path."""
import json,pathlib
from functools import lru_cache
from .chrome_hikaru_opening import choose,stock,VERSION
FILE=pathlib.Path(__file__).with_name('hikaru-overlap-book.json')
@lru_cache(maxsize=1)
def entries():
 x=json.loads(FILE.read_text());assert x['version']==VERSION
 return x['entries']
def choose_overlap(profile,b,ms,*,personality='hiraku',mode='bullet',base=60,increment=0,extension=False,practice=False,previous=None):
 old=stock(profile,b,ms,previous)
 if old is None:return None
 return choose(profile,b,ms,personality=personality,mode=mode,base=base,increment=increment,extension=extension,practice=practice,previous=previous,entries=entries())
