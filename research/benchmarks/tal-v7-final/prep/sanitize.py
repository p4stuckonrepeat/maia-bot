"""Preserve only game scores and basic factual headers; no annotations."""
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile
from collections import Counter

import chess.pgn


ROOT=Path(sys.argv[2])
TAL=Path(sys.argv[1])
PLAYERS=['Bronstein','Shirov','Alekhine']
TAL_TOKEN=re.compile(r'(?<![a-z])(?:tal|tahl|talj|tali|тал[ьъ]?)(?![a-zа-я])',re.I)

def games_from_archive(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise RuntimeError(f"Bad CRC: {path.name}")
        for filename in z.namelist():
            if not filename.lower().endswith('.pgn'):
                continue
            with io.TextIOWrapper(z.open(filename),encoding='latin-1',errors='strict') as file:
                while (g:=chess.pgn.read_game(file)) is not None:
                    yield g

def fingerprint(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def usable(g):
    if g.errors or g.headers.get('SetUp')=='1' or g.headers.get('Variant'):
        return ()
    b=g.board()
    moves=[]
    for move in g.mainline_moves():
        if move not in b.legal_moves:
            return ()
        moves.append(move.uci())
        b.push(move)
    return tuple(moves)

def export(g,moves):
    out=chess.pgn.Game()
    for key in ('Event','Site','Date','Round','White','Black','Result'):
        if v:=g.headers.get(key):
            out.headers[key]=v
    node=out
    for move in moves:
        node=node.add_variation(chess.Move.from_uci(move))
    return out.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False))

tal_sequences=set()
tal_prefixes=set()
tal_source_count=0
for g in games_from_archive(TAL):
    tal_source_count+=1
    moves=usable(g)
    if moves:
        tal_sequences.add(moves)
        if len(moves)>=24:
            tal_prefixes.add(moves[:24])
manifest={'tal_source':{'sha256':fingerprint(TAL),'total_games':tal_source_count,'legal_unique_move_sequences':len(tal_sequences)},
          'method':'Standard initial board, legal mainline; exact score dedup across all sources; drop Tal alias, Tal exact moves, or 24-ply Tal prefix; retain factual PGN tags/moves only. No annotations or variations.',
          'partitions':{'train_pre1982':{},'later_exploratory_only':{}},'source':{}}
records=[]
seen=set()
for player in PLAYERS:
    archive=ROOT/f'{player}.zip'
    if not archive.exists():
        continue
    counters=Counter()
    for g in games_from_archive(archive):
        counters['source_games']+=1
        moves=usable(g)
        if len(moves)<10:
            counters['invalid_or_short']+=1
            continue
        white,black=[g.headers.get(x,'') for x in ('White','Black')]
        if any(TAL_TOKEN.search(x) for x in (white,black)):
            counters['tal_alias']+=1
            continue
        if moves in tal_sequences:
            counters['tal_exact_score']+=1
            continue
        if len(moves)>=24 and moves[:24] in tal_prefixes:
            counters['tal_shared_24ply_prefix']+=1
            continue
        if moves in seen:
            counters['exact_duplicate']+=1
            continue
        white_target=player.casefold() in white.casefold()
        black_target=player.casefold() in black.casefold()
        if white_target==black_target:
            counters['no_unique_source_player']+=1
            continue
        year_s=g.headers.get('Date','')[:4]
        if not year_s.isdigit() or not (1700<=int(year_s)<=2026):
            counters['missing_or_invalid_year']+=1
            continue
        year=int(year_s)
        seen.add(moves)
        records.append((player,year,export(g,moves),moves))
        counters['retained']+=1
    manifest['source'][player]={'url':f'https://www.pgnmentor.com/players/{player}.zip','source_sha256':fingerprint(archive),
                                'source_bytes':archive.stat().st_size,**dict(counters)}
for split,predicate in [('train_pre1982',lambda y:y<1982),('later_exploratory_only',lambda y:y>=1982)]:
    for player in PLAYERS:
        selected=[(year,pgn,moves) for label,year,pgn,moves in records if label==player and predicate(year)]
        if not selected:continue
        selected.sort(key=lambda t:(t[0],t[2]))
        path=ROOT/f'{player}-{split}.pgn'
        path.write_text('\n\n'.join(x[1] for x in selected)+'\n',encoding='utf-8')
        assert all(m not in tal_sequences and m[:24] not in tal_prefixes for _,_,m in selected)
        manifest['partitions'][split][player]={'games':len(selected),'years':[selected[0][0],selected[-1][0]],'name':path.name,'sha256':fingerprint(path)}
manifest['total_retained']=len(records)
(ROOT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
print(json.dumps(manifest,indent=2))
