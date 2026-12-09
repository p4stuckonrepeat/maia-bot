"""Validate and publish the completed benchmark with replayable evidence shards."""
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import chess
import chess.pgn
import numpy as np

ROOT=Path('research/v10/behavior-v1')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,data):path.write_text(json.dumps(data,indent=2)+'\n')


def main():
    raw=(ROOT/'decisions.jsonl').read_text().splitlines()
    rows=[json.loads(line) for line in raw]
    assert len(rows)==120
    for r in rows:
        b=chess.Board()
        for u in r['history']:
            m=chess.Move.from_uci(u);assert m in b.legal_moves;b.push(m)
        assert b.fen()==r['fen']
        assert all(chess.Move.from_uci(r[k]) in b.legal_moves for k in ('actual','current','native'))
        assert abs(sum(r['root_probabilities'].values())-1)<2e-6
    for i in range(8):
        (ROOT/f'decisions-{i+1:02d}.jsonl').write_text('\n'.join(raw[i*15:(i+1)*15])+'\n')
    manifest=json.loads((ROOT/'manifest.json').read_text())
    (ROOT/'manifest.json').write_text(json.dumps(manifest,separators=(',',':'))+'\n')
    report=json.loads((ROOT/'report.json').read_text());report['manifest_sha256']=sha(ROOT/'manifest.json')
    groups=sorted({r['game'] for r in rows})
    blocks=np.array([[sum((r['current']==r['actual'])-(r['native']==r['actual']) for r in rows if r['game']==g),
                      sum(r['current_nll']-r['native_nll'] for r in rows if r['game']==g),
                      sum(r['game']==g for r in rows)] for g in groups])
    rng=np.random.default_rng(101003);draw=blocks[rng.integers(len(blocks),size=(5000,len(blocks)))].sum(1)
    report['paired_game_bootstrap95']={'match_rate_current_minus_native':np.quantile(draw[:,0]/draw[:,2],[.025,.975]).tolist(),
                                       'nll_current_minus_native':np.quantile(draw[:,1]/draw[:,2],[.025,.975]).tolist()}
    report['replay_validation']={'positions':len(rows),'all_histories_and_choices_legal':True}
    write(ROOT/'report.json',report)
    arena=json.loads((ROOT/'arena-report.json').read_text());assert len(arena['games'])==6
    pgngames=[]
    with (ROOT/'games.pgn').open() as f:
        while (g:=chess.pgn.read_game(f)) is not None:
            assert not g.errors;b=g.board()
            for m in g.mainline_moves():assert m in b.legal_moves;b.push(m)
            outcome=b.outcome(claim_draw=True)
            assert g.headers['Result']==(outcome.result() if outcome else '*')
            if outcome is None:assert b.ply()==arena['cap']
            pgngames.append(g)
    assert len(pgngames)==6
    (ROOT/'games.pgn').write_text((ROOT/'games.pgn').read_text().rstrip()+'\n')
    traces=defaultdict(list)
    for line in (ROOT/'arena-decisions.jsonl').read_text().splitlines():
        r=json.loads(line);traces[(r['opening'],'white' if r['side'] else 'black')].append(line)
    for (opening,color),lines in traces.items():(ROOT/f'arena-{opening}-{color}.jsonl').write_text('\n'.join(lines)+'\n')
    outcomes=Counter()
    for g in arena['games']:
        outcomes['capped' if g['result']=='*' else 'draw' if g['result']=='1/2-1/2'
                 else 'win' if (g['result']=='1-0')==(g['color']=='white') else 'loss']+=1
    arena['outcomes_for_tal']=dict(outcomes);arena['pgn_replayed_legal_games']=6
    write(ROOT/'arena-report.json',arena)
    files=[p for p in ROOT.iterdir() if p.name not in ('decisions.jsonl','arena-decisions.jsonl','INDEX.json','REPORT.md')]
    write(ROOT/'INDEX.json',{'files':{p.name:sha(p) for p in sorted(files)},
                            'historical_shard_order':[f'decisions-{i+1:02d}.jsonl' for i in range(8)],
                            'arena_shard_order':[f"arena-{g['opening']}-{g['color']}.jsonl" for g in arena['games']],
                            'raw_historical_rows_sha256':sha(ROOT/'decisions.jsonl'),
                            'raw_arena_rows_sha256':sha(ROOT/'arena-decisions.jsonl')})
    r=report['current']['all'];n=report['native']['all']
    repertoire=json.loads((ROOT/'repertoire-report.json').read_text())['positions'][0]
    actual=repertoire['observed_tal_frequencies'];new=repertoire['updated_game_seeded']['frequencies']
    seq=r['sequences'];lines=[
      '# Tal v10 behavior benchmark and opening fix','',
      'The default Rapid selector matched 77/120 recorded Tal moves (64.2%) on 20 historical games. The native policy matched 76/120 (63.3%). This one-move difference is inconclusive; neural settings and weights were retained. This is a historical-style audit, not a human/not-human classifier or a platform-detection test.','',
      '| Measure | v10 Rapid | Native policy |','|---|---:|---:|',
      f"| Recorded move matches | {r['exact']}/120 | {n['exact']}/120 |",
      f"| Three consecutive own decisions | {seq['3']['exact_sequences']}/80 | {n['sequences']['3']['exact_sequences']}/80 |",
      f"| Five consecutive own decisions | {seq['5']['exact_sequences']}/40 | {n['sequences']['5']['exact_sequences']}/40 |",
      f"| Mean move NLL (lower is better) | {report['nll']['current']:.5f} | {report['nll']['native']:.5f} |",'',
      f"The v10 match-rate game-bootstrap interval is {100*r['game_bootstrap95'][0]:.1f}–{100*r['game_bootstrap95'][1]:.1f}%. The paired current-minus-native interval is {report['paired_game_bootstrap95']['match_rate_current_minus_native']}. These intervals cluster by game, not by independent ply. Overlapping sequence windows are not independent games.",'',
      '## Protocol','',
      'The fixed sample has 20 games (10 per screen/qualification role), five per color in each role, and six consecutive own decisions per game after ply 30. First-24-ply opening groups cannot cross roles. It includes 7 Tal wins, 10 draws and 3 Tal losses. Games use the original game-hash test partition, which has prior research exposure; neither archive nor neural pretraining can be certified unseen. Current v10 is evaluated in recorded, teacher-forced contexts with full history. No runtime book moves occur in this post-opening sample. Rapid uses the actual wallclock and board budgets, so depth may vary with hardware/load. Checkpoint and source hashes are in the manifest.','',
      '## What was fixed','',
      'The previous local client lacked a game seed. It therefore chose c4 in every one of 4,096 simulated fresh starting contexts, despite c4 accounting for only 11.8% of the book’s observed Tal starts. The old count^0.75 weighting also flattened the recorded repertoire and excluded some genuine rare alternatives.','',
      'The client now creates a random repertoire seed once per game context, passes it through to the API, and reuses it when revisiting positions. Known numeric game IDs retain their seed in session storage. If no stable ID is exposed, the fallback is stable within that board/page context; an anonymous reused board cannot always be distinguished from analysis navigation. The seed contains no page or player identifier. Unseeded review remains deterministic. Positive legal book counts are now sampled in their recorded proportions, without invented errors or arbitrary aggression.','',
      '| First move | Observed Tal book | Updated simulated selections |','|---|---:|---:|']
    for u in sorted(actual):lines.append(f'| {u} | {100*actual[u]:.2f}% | {100*new[u]:.2f}% |')
    lines += ['',
      'The 4,096 seeds per audited position are simulations, not played games. Marginal opening-frequency distance falls from 0.8824 to 0.0092 at the initial position; all five audited positions are within 0.011 of their book frequencies in total variation. This is calibration to the same pinned opening book, not out-of-book generalization. Client/server choices and legal moves are checked on 1,224 fixtures. Same game + same history remains stable; mode switching does not redraw the opening.','',
      '## Neural behavior findings','',
      'Search changed 10 native choices: four changes matched Tal where native did not, three lost an existing exact match, and three matched neither. A weaker correction of 1.0 produced two extra screen matches but two fewer qualification matches on a reused-horizon diagnostic. There is no consistent evidence to promote it. The bounded search coefficient remains 2.5. The previously rejected feature residual remains disabled. No random bad moves or response delays were added.','',
      'On these contexts, Tal’s material-exposure proxy occurs in 16/120 actual moves versus 18/120 v10 choices. Immediate quiet king-pressure growth occurs in only two actual moves and one v10 choice—far too few to validate quiet-preparation quality. These geometric proxies do not establish sound sacrifices, sustained compensation or a coherent attacking plan. One reviewed miss was a quiet Ng4 pressure move where v10 preferred Kg2. A single miss is not enough to justify an aggression bonus or a hard-coded exception.','',
      '## Standalone games','',
      f"Six games use Najdorf, closed Ruy Lopez and French Advance starts in both colors, Blitz budgets, and a 100-ply cap against greedy native DSC-150M. Outcomes for v10: {dict(outcomes)}. All six PGNs replay legally. Capped games are unfinished, not draws. The simulator ends on a legally available draw claim, including a claim by an announced next move; it does not measure a model’s decision to offer or claim a draw.",'',
      '| Opening | Tal color | Result | Termination | Own immediate reversals |','|---|---|---|---|---:|']
    for g in arena['games']:lines.append(f"| {g['opening']} | {g['color']} | {g['result']} | {g['termination']} | {g['immediate_own_move_reversals']} |")
    lines += ['',
      'A reversal or repetition can be sound human chess; the counts alone are not bot signatures. The opponent is the same frozen foundation, not a calibrated human rating anchor. Six games cannot establish Elo, grandmaster strength or stylistic authenticity. No Stockfish participates in either player’s decisions.','',
      '## Reproduce','',
      'Run `research.v10.behavior_benchmark` with the pinned Tal ZIP and DSC checkpoint (historical phase, then `--phase arena`), `research.v10.repertoire_audit`, and `research.v10.finish_behavior`. Raw historical decisions are published in eight ordered JSONL shards, and standalone decisions are split by opening/color. `INDEX.json` records evidence hashes.','',
      'The next meaningful improvements require a larger genuinely fresh qualification corpus with verified quiet preparation, compensation and negative examples, and sequence-level training/evaluation. This package does not claim exact Tal imitation or undetectability.','']
    (ROOT/'REPORT.md').write_text('\n'.join(lines))
    print(json.dumps({'historical_positions':len(rows),'verified_standalone_games':6,'outcomes':dict(outcomes)}))


if __name__=='__main__':main()
