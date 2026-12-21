"""Read decompressed Lichess standard monthly PGN on stdin, or judge cached games."""
import io
import json
import re
import sys
from pathlib import Path

import chess.pgn
import subprocess

TIERS = (1600, 1800, 2000, 2200, 2400, 2600, 2720, 3200)


def tier_for(h):
    if (not h.get("Event", "").startswith("Rated ") or h.get("Termination") != "Normal"
            or "BOT" in (h.get("WhiteTitle"), h.get("BlackTitle")) or "FEN" in h):
        return None
    ratings = [h.get(side + "Elo", "") for side in ("White", "Black")]
    if all(r.isdigit() for r in ratings):
        return next((t for t in TIERS if all(abs(int(r)-t) <= 50 for r in ratings)), None)


def sample(stream):
    groups = {t: [] for t in TIERS}
    seen = set()
    for line in stream:
        if not line.startswith('[Event "Rated '):
            continue
        headers = line
        for line in stream:
            if not line.strip():
                break
            headers += line
        h = dict(re.findall(r'^\[(\w+) "(.*)"\]', headers, re.M))
        tier = tier_for(h)
        if not tier or len(groups[tier]) >= 100 or h["Site"] in seen:
            continue
        moves = next(stream, "")
        if not moves.endswith("\n") or "20." not in moves or "%clk" not in moves:
            continue
        game = chess.pgn.read_game(io.StringIO(headers + "\n" + moves))
        if game.errors or game.end().ply() < 40:
            continue
        clocks = [float(h["TimeControl"].split("+")[0])] * 2
        record = []
        for node in game.mainline():
            side = len(record) % 2
            record.append([node.move.uci(), clocks[side]])
            clocks[side] = node.clock()
        groups[tier].append(dict(site=h["Site"], ratings=[int(h[s+"Elo"]) for s in ("White","Black")],
                                 tc=h["TimeControl"], moves=record))
        seen.add(h["Site"])
        if all(len(g) == 100 for g in groups.values()):
            break
    return groups


def phase(board):
    if board.ply() < 10:
        return "opening"
    return "endgame" if len(board.piece_map()) <= 12 else "middlegame"


def judge(engine, game):
    board = chess.Board()
    losses = []
    def score():
        if board.is_checkmate():
            return -1000
        if board.is_game_over():
            return 0
        print("position fen", board.fen(), "\ngo nodes 5000", file=engine.stdin, flush=True)
        value = None
        for line in engine.stdout:
            if line.startswith("bestmove"):
                if value is None:
                    raise ValueError("Missing score")
                return max(-1000, min(1000, value))
            match = re.search(r"score (cp|mate) (-?\d+)", line)
            if match:
                value = int(match[2]) * (10000 if match[1] == "mate" else 1)
        raise EOFError("Engine stopped")
    print("ucinewgame", file=engine.stdin)
    before = score()
    for uci, clock in game["moves"]:
        board.push_uci(uci)
        after = score()
        losses.append(max(0, before + after))
        before = after
    return losses


if __name__ == "__main__":
    if len(sys.argv) == 1:
        json.dump(sample(sys.stdin), sys.stdout)
    else:
        games = json.loads(Path(sys.argv[1]).read_text())
        engine = subprocess.Popen([sys.argv[2]], stdin=-1, stdout=-1, text=True)
        try:
            if not engine.stdout.readline().startswith("Stockfish 15.1 "):
                raise ValueError("Expected Stockfish 15.1")
            for tier, group in games.items():
                for game in group:
                    print(json.dumps([game["site"], judge(engine, game)]), flush=True)
        finally:
            engine.stdin.close()
            engine.wait()
