"""Reproduce the v2 fine-tuning split; admit only completed Phase5 screen tests."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import random
import re
import zipfile

import chess
import chess.pgn
from tal.protocol import fingerprint, game_id, partition

ARCHIVE = '4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd'
SCREEN = 'ea86b4bbe1254da6924a516409ba6d9575e331c5f6725e136ca82d0b0ec654e7'
DEV = 'bef6fc08fc72b03885cb6103733af3fc646be0d07ab72cea96bd25f0310c2fc3'
SPLIT = '2ababcd1cb4cc722f652397cbc958137a27dbd3b2c24e3675acce035b8cd6d99'
RESULTS = {'1-0','0-1','1/2-1/2'}

def digest(path):
    with open(path,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def games(stream):
    while (game := chess.pgn.read_game(stream)) is not None:
        yield game

def identify(game):
    h = game.headers
    w, b = [bool(re.match(r'^Tal\b', h.get(c,''))) for c in ('White','Black')]
    if w == b or h.get('Variant') or h.get('SetUp') == '1':
        return None
    moves = [m.uci() for m in game.mainline_moves()]
    if len(moves) < 10:
        return None
    return {'tal': w, 'moves': moves}

def previously_scored(test):
    order = list(range(len(test)))
    random.Random(17).shuffle(order)
    selected, n = [], 0
    for i in order:
        g=test[i]; n+=sum((ply%2==0)==g['tal'] for ply in range(len(g['moves'])))
        selected.append(g)
        if n>=2000: break
    if (len(selected),n)!=(59,2038):
        raise ValueError(f'published test exposure mismatch: {(len(selected),n)}')
    return selected

def classifier_inputs(archive):
    if digest(archive) != ARCHIVE:
        raise ValueError('Tal archive fingerprint mismatch')
    with zipfile.ZipFile(archive) as z:
        members=[p for p in z.infolist() if p.filename.lower().endswith('.pgn')]
        if len(members)!=1 or members[0].file_size>50_000_000:
            raise ValueError('unexpected Tal archive member')
        train, dev, test = partition(i for g in games(io.StringIO(z.read(members[0]).decode('latin-1')))
                                     if (i:=identify(g)) is not None)
    if fingerprint(train,dev,test)!=SPLIT or tuple(map(len,(train,dev,test)))!=(1928,263,239):
        raise ValueError('split does not match exact release training protocol')
    prior = previously_scored(test)
    return train,dev,test,prior

def run(archive,screen,out,role='screen'):
    expected={'screen':SCREEN,'dev':DEV}[role]
    if digest(screen)!=expected or any('reserve' in str(p).casefold() for p in screen.resolve().parts):
        raise ValueError('only the pinned Phase5 nonreserve screen or dev input is allowed')
    train,dev,test,prior=classifier_inputs(archive)
    excluded=train+dev+prior
    used={tuple(g['moves']) for g in excluded}
    # Complete shorter duplicate or same long prefix indicates potential archive alias.
    aliases={tuple(g['moves'][:40]) for g in excluded if len(g['moves'])>=40}
    training_prefixes={tuple(g['moves'][:12]) for g in train if len(g['moves'])>=12}
    short={k for k in used if len(k)<40}
    used_prefixes={k[:n] for n in {len(k) for k in used if len(k)<40} for k in used if len(k)>=n}
    eligible={game_id(g) for g in test}-{game_id(g) for g in prior}
    out.mkdir(parents=True,exist_ok=False)
    dropped={'not_completed':0,'not_unscored_v2_test':0,'score_or_alias':0}
    p=out/'historical-test.pgn'; ids=[]
    with screen.open(encoding='utf-8') as f,p.open('x',encoding='utf-8') as of:
        for index,g in enumerate(games(f)):
            i=identify(g)
            if i is None or g.errors or g.headers.get('Result') not in RESULTS:
                dropped['not_completed']+=1; continue
            gid=game_id(i); seq=tuple(i['moves'])
            if gid not in eligible:
                dropped['not_unscored_v2_test']+=1; continue
            if seq in used or len(seq)<40 and seq in used_prefixes or seq[:40] in aliases or any(seq[:len(x)]==x for x in short):
                dropped['score_or_alias']+=1; continue
            print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=of,end='\n\n')
            index_key='phase5_screen_index' if role=='screen' else 'phase5_source_index'
            ids.append({'id':gid,index_key:index,'shares_12ply_training_prefix':seq[:12] in training_prefixes,
                        **({'result':g.headers['Result']} if role!='screen' else {}),
                        'year': g.headers['Date'][:4],'event':g.headers['Event'],'site':g.headers['Site']})
    if not ids or len({i['id'] for i in ids})!=len(ids):
        raise ValueError('empty or duplicate eligible game set')
    summary={'procedure':f'Phase5 {role} ∩ original v2 test minus published benchmark subset, matched/excluded alias checks',
             'archive_sha256':ARCHIVE,'screen_sha256':expected,'v2_split_fingerprint':SPLIT,'split_game_counts':[1928,263,239],
             'published_test_games_excluded':len(prior),'eligible_games':len(ids),'excluded':dropped,
             'historical_test_pgn_sha256':digest(p),'game_provenance':ids,
             'limits':['No explicit reserve partition or game records were opened for scoring.',
             'The original public archive is read solely to reconstruct the known training/development/test split.',
             'Does not establish upstream Maia pretraining absence, book provenance or absence of reuse in all earlier studies.']}
    if role!='screen':
        # Keep the older frozen screen byte-for-byte; the dev sidecar names its source role explicitly.
        summary={k:v for k,v in summary.items() if k!='screen_sha256'}
        summary=dict(list(summary.items())[:2]+[('source_role',role),('source_sha256',expected)]+list(summary.items())[2:])

    (out/'historical-test-manifest.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k!='game_provenance'},indent=2))

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for key in ('archive','screen','out'):q.add_argument('--'+key,type=Path,required=True)
    q.add_argument('--role',choices=('screen','dev'),default='screen')
    a=q.parse_args()
    run(a.archive,a.screen,a.out,a.role)

if __name__=='__main__':main()
