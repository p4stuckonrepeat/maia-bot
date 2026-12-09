"""Operational calibration: play identical Stockfish anchors against each other, offline."""
import argparse
from pathlib import Path
import chess.engine
from research.v6_independent import arena

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument('--stockfish',type=Path,required=True)
    q.add_argument('--out',type=Path,required=True)
    a=q.parse_args()
    digest=arena.sha(a.stockfish)
    if digest!='7fecbc0b26454b62be5e3b237b58dc5666401b56e520aeb1b0bf8f53fa8f2ef3':
        raise ValueError('run requires pinned Stockfish 17.1 build')
    a.out.mkdir(parents=True,exist_ok=False)
    p=a.out/'games.pgn'; cap=200
    openings=list(arena.OPENINGS)[:4]
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as high, \
            chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as low, p.open('x') as f:
        for engine in (high,low):engine.configure({'Threads':1,'Hash':32})
        def high_move(board):
            return high.play(board,chess.engine.Limit(nodes=600),game=object()).move
        title='Stockfish 17.1 600 nodes'; opponent='Stockfish 17.1 150 nodes'
        r=arena.play(high_move,low,openings,title,opponent,150,cap,f)
    arena.write(a.out/'games.json',dict(protocol=arena.PROTOCOL,policy=title,opponent=opponent,
        cap=cap,policy_nodes=600,nodes=150,opponent_threads=1,hash_mib=32,
        pgn_sha256=arena.sha(p),opponent_sha256=digest,policy_sha256=digest,games=r,
        notes=['Operational match between anchors, no human Elo anchored.',
               'Both sides reset search table each decision; paired starts and colors.']))
    _, rows=arena.verify(a.out)
    result=arena.outcome(rows)
    arena.write(a.out/'summary.json',result)
    print(result,flush=True)
if __name__=='__main__':main()
