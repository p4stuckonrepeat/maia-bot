"""Descriptive offline Tal/comparable-GM motif rates; never open screen or reserve."""
from __future__ import annotations
import argparse,collections,hashlib,json,re,unicodedata
from pathlib import Path
import numpy as np
import chess
from research.unseen_benchmark import read_games,phase,key

PEOPLE=('Tal','Bronstein','Petrosian','Karpov')
NAMES=('quiet_preparation','sustained_pressure','sustained_material_deficit','immediate_pressure')
VAL={1:1,2:3,3:3,4:5,5:9}

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def surname(n):
    w=''.join(c for c in unicodedata.normalize('NFKD',n) if not unicodedata.combining(c)).casefold()
    return re.sub(r'[^a-z]+',' ',w).strip().split(' ')[0]
def person(n):
    s=surname(n)
    return next((p for p in PEOPLE if s==p.lower()),None)
def elo(g,c):
    x=g.headers.get(('White' if c else 'Black')+'Elo','')
    return int(x) if x.isdigit() else None
def pressure(b,c):
    k=b.king(not c)
    if k is None:return 0
    return sum(b.attackers_mask(c,s).bit_count() for s in chess.scan_forward(chess.BB_KING_ATTACKS[k]|chess.BB_SQUARES[k]))
def mat(b,c):
    return sum(v*((b.pieces_mask(p,c).bit_count())-b.pieces_mask(p,not c).bit_count()) for p,v in VAL.items())
def extract(g, side, year, opp, er):
    b=g.board(); seq=list(g.mainline_moves())
    # Pre- and post-action snapshots across the played continuation. Motifs are descriptive labels.
    ps=[]; ms=[]; cs={}
    for i,m in enumerate(seq):
        pp=pressure(b,side); mm=mat(b,side)
        ps.append(pp);ms.append(mm)
        if b.turn==side and b.fullmove_number>15 and i+10<=len(seq):
            c=(year//5,int(side),phase(b),int(mm>=2)-int(mm<=-2),
               int(pp>=4)+int(pp>=8),int(pressure(b,not side)>=4)+int(pressure(b,not side)>=8),int(b.is_check()))
            mb=b.legal_moves.count()
            cs[i]=(c,mb,not b.is_capture(m) and not b.gives_check(m))
        b.push(m)
    ps.append(pressure(b,side));ms.append(mat(b,side))
    opening=seq[0].uci() if seq[0].uci() in ('d2d4','e2e4') else 'other'
    output=[]
    for i,(c,k,q) in cs.items():
        p=ps[i]; m=ms[i]
        quiet=q and ps[i+10]>=p+3 and ms[i+4]>=m-1
        sustained=ps[i+4]>=p+2 and ps[i+6]>=p+2 and ps[i+10]>=p+3
        deficit=all(ms[i+h]<=m-2 for h in (2,4,6))
        immediate=ps[i+1]>=p+2
        output.append((c,c+(int(k>=24)+int(k>=40),opening),opp,er,(quiet,sustained,deficit,immediate)))
    return output
def collection(src,lo,hi):
    done=collections.defaultdict(list);counts={}; meta={}
    gamesets=collections.defaultdict(list)
    for n,paths in src.items():
        counts[n]=collections.Counter()
        for path in paths:
            for g in read_games(path):
                y=g.headers['Date'][:4]
                if not y.isdigit() or not lo<=int(y)<=hi:continue
                names={True:g.headers['White'],False:g.headers['Black']}
                ident={c:person(s) for c,s in names.items()}
                if set(ident.values())-{None,n}:
                    counts[n]['head_to_head_removed']+=1
                    continue
                sides=[c for c,s in ident.items() if s==n]
                if len(sides)!=1: counts[n]['no_unique_target']+=1; continue
                k=key(g)
                if len(k)<42:counts[n]['too_short']+=1;continue
                gamesets[k[:24]].append((n,g,sides[0],int(y),k,surname(names[not sides[0]])))
    for group in gamesets.values():
        group.sort(key=lambda t:(-len(t[4]),t[0],t[4]))
        seen=[]
        for n,g,c,y,k,opp in group:
            # Score overlap across players invalidates either candidate; focal games
            # already removed by player tags. Keep longest score within identity.
            if any(k[:min(len(k),len(s[4]))]==s[4][:min(len(k),len(s[4]))] and n!=s[0] for s in group):
                counts[n]['cross_identity_duplicate']+=1;continue
            if any(t[:len(k)]==k for t in seen):
                counts[n]['own_duplicate_or_truncated']+=1;continue
            seen.append(k)
            er=(elo(g,c),elo(g,not c))
            rows=extract(g,c,y,opp,er)
            if not rows:continue
            counts[n]['games']+=1; counts[n]['positions']+=len(rows)
            counts[n]['both_elo_recorded']+=all(e is not None for e in er)
            done[n].append(rows)
    return done,counts
def adjusted(done,mode,boots=2000):
    # All-player common support; same fixed Tal reference weights for every arm.
    support_by={n:collections.Counter() for n in PEOPLE}
    if mode=='opponent':
        oo={n:set(r[2] for game in done[n] for r in game) for n in PEOPLE}
        everyone=set.intersection(*oo.values())
    else: everyone=None
    def strata(r):
        if mode=='strict':return r[1]
        if mode=='opponent':return r[0] if r[2] in everyone else None
        if mode=='rated':
            if any(e is None for e in r[3]):return None
            return r[0]+tuple((e//150)*150 for e in r[3])
        return r[0]
    for n in PEOPLE:
        for i,game in enumerate(done[n]):
            support_by[n].update({k for r in game if (k:=strata(r)) is not None})
    shared=set.intersection(*({k for k,v in c.items() if v>=3} for c in support_by.values()))
    if not shared:return {'shared_strata':0}
    ix={s:i for i,s in enumerate(sorted(shared))}
    N=len(ix); sums={}; matrix={}; fit={}
    for n in PEOPLE:
        xs=np.zeros((len(done[n]),N,1+len(NAMES)),dtype=np.int32)
        for j,game in enumerate(done[n]):
            for row in game:
                s=ix.get(strata(row))
                if s is None:continue
                xs[j,s,0]+=1
                xs[j,s,1:]+=row[-1]
        xs=xs[xs[:,:,0].sum(1)>0];sums[n]=xs.sum(axis=0);matrix[n]=xs
    weights=sums['Tal'][:,0].astype(float);weights/=weights.sum()
    rng=np.random.default_rng(15207)
    draws={}
    for n,xs in matrix.items():
        # Joint whole-game resampling; common-support Tal weights held fixed.
        den=sums[n][:,0]; rates=sums[n][:,1:]/den[:,None]
        point=weights@rates
        hat=np.zeros((boots,len(NAMES)))
        for j in range(boots):
            a=xs[rng.integers(len(xs),size=len(xs))].sum(0)
            ok=a[:,0]>0
            valid=weights[ok]
            # if a rare stratum disappears for a draw, substitute original
            # within-stratum estimate to preserve fixed reference composition.
            hat[j]=weights[~ok]@rates[~ok]+valid@(a[ok,1:]/a[ok,0,None])
        draws[n]=hat
        fit[n]={'games':len(xs),'positions':int(den.sum()),
                    'raw_matched_counts':dict(zip(NAMES,sums[n][:,1:].sum(0).tolist())),
                    'tal_standardized_rates':dict(zip(NAMES,point.tolist()))}
    for n in PEOPLE[1:]:
        d=draws['Tal']-draws[n]
        fit[n]['tal_minus_comparator_95_pp']={k:[100*(fit['Tal']['tal_standardized_rates'][k]-fit[n]['tal_standardized_rates'][k]),*(100*np.quantile(d[:,i],[.025,.975])).tolist()] for i,k in enumerate(NAMES)}
    return {'shared_strata':N,'supported':fit,'eligible_common_named_opponents':len(everyone) if everyone is not None else None}
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--tal-fit',required=True,type=Path,action='append')
    a.add_argument('--related',required=True,type=Path);a.add_argument('--out',required=True,type=Path)
    a.add_argument('--lo',type=int,default=1961);a.add_argument('--hi',type=int,default=1981)
    args=a.parse_args()
    # Reserve/screen must not be used, even if supplied accidentally.
    if any(any(word in p.name.lower() for word in ('reserve','screen','test')) for p in args.tal_fit):a.error('only fit/development PGNs')
    src={'Tal':args.tal_fit,'Bronstein':[args.related/'Bronstein-contrast_pre1982.pgn'],
         'Petrosian':[args.related/'Petrosian-train_pre1982.pgn'],'Karpov':[args.related/'Karpov-train_pre1982.pgn']}
    done,counts=collection(src,args.lo,args.hi)
    print('loaded',dict(counts),flush=True)
    tested={m:adjusted(done,m) for m in ('common','strict','opponent','rated')}
    report={'years':[args.lo,args.hi],'sources':{n:{p.name:sha(p) for p in files} for n,files in src.items()},'population':counts,
            'adjusted':tested,
            'labels':{'quiet_preparation':'Noncapture, noncheck; >=3 more king-ring attacking links by +10 plies and no >1 pawn material drop at +4, matching previous retrospective label.',
                      'sustained_pressure':'>=2 more king-ring attacking links at +4 and +6, and >=3 at +10.',
                      'sustained_material_deficit':'Relative net material falls by >=2 pawns at each of +2/+4/+6; not proof of sacrifice.',
                      'immediate_pressure':'>=2 extra attacking links immediately.'},
            'protocol':'Tal development/fit only. Completed legal scores; no book annotations. Remove every focal-player head-to-head from all inputs and exact/truncated legal-move scores across identities. Only mover positions after turn 15 and at least ten continuation plies. Match 5-year period, color, phase, material sign at ±2, own/opponent pre-move pressure bins and check status. Strict adds mobility bin and first-move d4/e4/other. Opponent subset requires opponent surname found across all four corpora (not exact pairing). Rated subset requires both ratings and exact 150-Elo stratum. Minimum three independent games per player per stratum. Each arm standardized to matched Tal strata. 2000 whole-game bootstrap resamples per player conditional on frozen Tal weights; intervals exploratory, no multiplicity correction.',
            'limitations':'Realized historical continuation label depends on opponent play and on positions reached, not intended plans or prospective inference. Broad temporal, rating, repertoire and archive confounds remain. No known time controls. No screen/reserve or unchecked annotations. No policy fit or promotion.'}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
if __name__=='__main__':main()
