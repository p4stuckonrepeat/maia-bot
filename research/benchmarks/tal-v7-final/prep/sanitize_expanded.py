"""Extension for the pre-1982 contrastive player controls."""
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
SOURCES={
 'Petrosian':('Petrosian.zip','https://www.pgnmentor.com/players/Petrosian.zip','player game archive'),
 'Karpov':('Karpov.zip','https://www.pgnmentor.com/players/Karpov.zip','player game archive'),
}
TAL_TOKEN=re.compile(r'(?<![a-z])(?:tal|tahl|talj|tali|тал[ьъ]?)(?![a-zа-я])',re.I)
FIELDS=('Event','Site','Date','Round','White','Black','Result','WhiteElo','BlackElo','TimeControl','ECO')

def games(file):
    while (g:=chess.pgn.read_game(file)) is not None:
        yield g

def archived(path):
    if path.suffix=='.zip':
        with zipfile.ZipFile(path) as z:
            if z.testzip() is not None: raise RuntimeError(f"Bad CRC: {path.name}")
            for name in z.namelist():
                if name.lower().endswith('.pgn'):
                    with io.TextIOWrapper(z.open(name),encoding='latin-1') as f: yield from games(f)
    else:
        with path.open(encoding='utf-8-sig',errors='strict') as f: yield from games(f)

def fingerprint(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def usable(g):
    if g.errors or g.headers.get('SetUp')=='1' or g.headers.get('Variant'):return ()
    # python-chess mainline SAN parser has already enforced legality.
    return tuple(m.uci() for m in g.mainline_moves())

def export(g,moves):
    out=chess.pgn.Game()
    for key in FIELDS:
        if v:=g.headers.get(key):
            if key.endswith('Elo') and (not v.isdecimal() or not 1<=int(v)<=3500): continue
            if key=='TimeControl' and v in ('?','-','0'):continue
            out.headers[key]=v
    node=out
    for move in moves: node=node.add_variation(chess.Move.from_uci(move))
    return out.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False))

tal_sequences={m for g in archived(TAL) if (m:=usable(g))}
tal_prefixes={m[:24] for m in tal_sequences if len(m)>=24}
seen={m for tag in ('Bronstein','Alekhine','Shirov')
      for file in ROOT.glob(f'{tag}-*.pgn') for g in archived(file) if (m:=usable(g))}
old_unique=len(seen)
# Restore rating metadata to exact frozen move scores; never replace frozen files.
for oldp in ('Bronstein','Alekhine','Shirov'):
    frozen=ROOT/f'{oldp}-train_pre1982.pgn'
    if not frozen.exists(): continue
    keep={usable(g) for g in archived(frozen)}
    ratings=[]; found=set(); field_counts=Counter()
    for g in archived(ROOT/f'{oldp}.zip'):
        moves=usable(g)
        if moves not in keep or moves in found: continue
        found.add(moves)
        ratings.append(export(g,moves))
        for field in ('WhiteElo','BlackElo','TimeControl'):
            v=g.headers.get(field,'')
            if v and v not in ('?','-','0') and (not field.endswith('Elo') or v.isdecimal() and 1<=int(v)<=3500):field_counts[field]+=1
        if all((e:=g.headers.get(k,'' )).isdecimal() and 1<=int(e)<=3500 for k in ('WhiteElo','BlackElo')):field_counts['both_elo']+=1
    if found!=keep:raise RuntimeError('Frozen dataset mismatch for '+oldp)
    dest=ROOT/f'{oldp}-contrast_pre1982.pgn'
    dest.write_text('\n\n'.join(ratings)+'\n',encoding='utf-8')
    print(oldp,'restored',dest.name,len(found),dict(field_counts),fingerprint(dest),flush=True)
manifest={'tal_source':{'sha256':fingerprint(TAL),'legal_unique_move_sequences':len(tal_sequences)},
          'method':'Require standard legal mainline and exactly one named archive player, no Tal aliases or overlapping Tal full moves/shared 24-ply prefix, no exact duplicate in original related-player outputs or expansion. Train uses years <1982 only; preserve standard factual headers and any recorded Elo/ECO, strip comments, annotations and variations.',
          'old_related_move_scores':old_unique,'fields_allowed':FIELDS,'sources':{}}
for player,(filename,url,selection) in SOURCES.items():
    path=ROOT/filename
    if not path.exists():
        manifest['sources'][player]={'unavailable':True,'url':url}
        continue
    counter=Counter(); fields=Counter(); elos=[]; oppon=[]; results=Counter()
    accepted=[]
    for g in archived(path):
        counter['source_games']+=1
        moves=usable(g)
        if len(moves)<10: counter['invalid_or_short']+=1; continue
        white,black=[g.headers.get(x,'') for x in ('White','Black')]
        if any(TAL_TOKEN.search(x) for x in (white,black)): counter['tal_alias']+=1; continue
        if moves in tal_sequences: counter['tal_exact_score']+=1; continue
        if len(moves)>=24 and moves[:24] in tal_prefixes: counter['tal_shared_24ply_prefix']+=1; continue
        if moves in seen: counter['exact_duplicate']+=1; continue
        wt=player.casefold() in white.casefold(); bt=player.casefold() in black.casefold()
        if wt==bt: counter['no_unique_source_player']+=1; continue
        year_s=g.headers.get('Date','')[:4]
        if not year_s.isdigit() or not (1700<=int(year_s)<=2026):counter['missing_or_invalid_year']+=1;continue
        year=int(year_s)
        if year>=1982:counter['later_than_training_window']+=1;continue
        seen.add(moves)
        for key in FIELDS:
            value=g.headers.get(key,'')
            if value and value not in ('?','????.??.??','*') and (not key.endswith('Elo') or value.isdecimal() and 1<=int(value)<=3500):
                fields[key]+=1
                if key.endswith('Elo'):
                    ours=(key=='WhiteElo')==wt
                    (elos if ours else oppon).append(int(value))
        if all((e:=g.headers.get(k,'' )).isdecimal() and 1<=int(e)<=3500 for k in ('WhiteElo','BlackElo')):fields['both_elo']+=1
        res=g.headers.get('Result','*')
        results['draw' if res=='1/2-1/2' else 'win' if (res=='1-0' and wt) or (res=='0-1' and bt) else 'loss' if res in ('1-0','0-1') else 'unknown']+=1
        accepted.append((year,export(g,moves)))
    if accepted:
        accepted.sort(key=lambda t:(t[0],t[1]))
        outfile=ROOT/f'{player}-train_pre1982.pgn'
        outfile.write_text('\n\n'.join(x[1] for x in accepted)+'\n',encoding='utf-8')
        output={'games':len(accepted),'years':[accepted[0][0],accepted[-1][0]],'name':outfile.name,'sha256':fingerprint(outfile),
                 'field_counts':dict(fields),'target_recorded_elo':{'games':len(elos),'range':[min(elos),max(elos)] if elos else None},
                 'opponent_recorded_elo':{'games':len(oppon),'range':[min(oppon),max(oppon)] if oppon else None},
                 'results':dict(results)}
    else: output=None
    manifest['sources'][player]={'url':url,'selection':selection,'source_sha256':fingerprint(path),
                                 'source_bytes':path.stat().st_size,**dict(counter),'output':output}
    print(player,json.dumps(manifest['sources'][player]),flush=True)
(ROOT/'manifest-expanded.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
