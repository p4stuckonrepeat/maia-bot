"""Fixed cross-archive completed-game supplement; no reserve or held-out scores used to choose games."""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path
import unicodedata
import zipfile

import chess
import chess.pgn
from tal.protocol import game_id
from research.v6_independent.split_guard import ARCHIVE, RESULTS, digest, games, identify

EXTERNAL="0769d2f5684ee6487a7709a48aa133ae9bd86d5f4c8d61cbc6150013f71a4012"
MAX_GAMES=16

def canon(s):
    return ''.join(k.lower() for k in unicodedata.normalize("NFKD",s) if k.isalnum())

def info(game, strict=False):
    rec=identify(game)
    if not rec:
        # The alternate archive sometimes stores the first name first.
        tags=['tal' in [t.lower() for t in game.headers.get(c,'').replace(',',' ').split()] for c in ('White','Black')]
        if tags[0]==tags[1] or game.headers.get('Variant') or game.headers.get('SetUp')=='1':
            return None
        rec={'tal':tags[0],'moves':[m.uci() for m in game.mainline_moves()]}
    if strict and (game.errors or game.headers.get('Result') not in RESULTS or
         len(rec['moves'])<24 or game.board().fen()!=chess.STARTING_FEN):
        return None
    h=game.headers
    opp=h['Black' if rec['tal'] else 'White']
    # Unstable archive spellings need conservative move overlap too.
    opp=canon(opp.split(',')[0] if ',' in opp else opp.split()[-1] if opp.split() else '')
    return rec,(h['Date'][:4],opp,rec['tal']),h['Date']

def run(archive,external,out):
    if digest(archive)!=ARCHIVE or digest(external)!=EXTERNAL:
        raise ValueError('archive hash mismatch')
    orig=set(); identical_prefix=set(); by_opp=defaultdict(list)
    with zipfile.ZipFile(archive) as z:
        with io.TextIOWrapper(z.open(next(a for a in z.infolist() if a.filename.lower().endswith('.pgn'))),encoding='latin-1') as f:
            for g in games(f):
                v=info(g)
                if v:
                    r,k,d=v;m=tuple(r['moves'])
                    orig.add(m);identical_prefix.add(m[:24]);by_opp[k].append((m,d))
    pairs=[]; unique=set(); seen_prefix=set(); stats=Counter()
    with external.open(encoding='utf-8-sig',errors='strict') as f:
        for index,g in enumerate(games(f)):
            v=info(g,True)
            if not v:stats['ineligible']+=1;continue
            r,k,d=v;m=tuple(r['moves'])
            if m in orig or m[:24] in identical_prefix:
                stats['exact_score_or_shared_24ply']+=1;continue
            if any(d==d0 and '?' not in d or sum(a==b for a,b in zip(m,q))>=max(14,int(.70*min(len(m),len(q))))
                   for q,d0 in by_opp[k]):
                stats['probable_alias']+=1;continue
            if m in unique or m[:24] in seen_prefix:
                stats['same_archive_duplicate_or_prefix']+=1;continue
            unique.add(m);seen_prefix.add(m[:24])
            gid=game_id(r); selector=hashlib.sha256(('tal-v6-external-predeclared-v1:'+gid).encode()).hexdigest()
            pairs.append((selector,g,{'id':gid,'archive_index':index,'year':g.headers['Date'][:4],
               'event':g.headers['Event'],'site':g.headers['Site'],'color':'white' if r['tal'] else 'black','result':g.headers['Result']}))
    out.mkdir(parents=True,exist_ok=False)
    p=out/'historical-external.pgn'; data=sorted(pairs,key=lambda x:x[0])[:MAX_GAMES]
    if not data:raise ValueError('no external games after quarantine')
    with p.open('x',encoding='utf-8') as f:
        for _,g,_ in data:
            # Standardize Tal's player field for the historical runner without keeping annotations.
            r,_,_=info(g,True)
            g.headers['White' if r['tal'] else 'Black']='Tal, Mikhail'
            print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=f,end='\n\n')
    m={'procedure':'min fixed hash among distinct completed alternate-archive scores after pinned known-archive exclusion',
       'external_url':'https://classicchess.com/api/v1/public/games/export/?archive_player=mikhail-tal',
       'external_sha256':EXTERNAL,'excluded_against_archive_sha256':ARCHIVE,'available':len(pairs),
       'eligible_games':len(data),'exclusions':dict(stats),'historical_test_pgn_sha256':digest(p),
       'game_provenance':[g for _,_,g in data],
       'limits':['Distinct score/prefix screening does not prove upstream independence; metadata may vary.',
                 'The curated source is not representative of the career; report separately from PGN Mentor.',
                 'No evaluation is run on a Phase5 reserve, training archive, or a live game.']}
    (out/'historical-external-manifest.json').write_text(json.dumps(m,indent=2)+'\n')
    print(json.dumps({k:v for k,v in m.items() if k!='game_provenance'},indent=2))

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for key in ('archive','external','out'):q.add_argument('--'+key,type=Path,required=True)
    a=q.parse_args();run(a.archive,a.external,a.out)

if __name__=='__main__':main()
