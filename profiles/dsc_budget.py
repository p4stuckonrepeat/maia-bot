"""Per-game error allowance for identified ChessDS practice games."""
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

import chess
import chess.engine

_ROOT = Path(__file__).resolve().parents[1] / "calibration"
STATS = json.loads((_ROOT / "human-stats.json").read_text())
SETTINGS = json.loads((_ROOT / "pilot/settings.json").read_text())


def tier_for(target):
    if target > 2720:
        return None
    return min(SETTINGS, key=lambda t: abs(int(t) - target))


def controls(board, tier, clock, form, reduced):
    i = 0 if board.ply() < 10 else 2 if board.occupied.bit_count() <= 12 else 1
    row = SETTINGS[tier]
    k = row["k"][i]
    if reduced:
        k *= 250 / row["k"][1]
    return (("opening", "middlegame", "endgame")[i], k * clock * form,
            row["temperature"][i] * clock**.25, row["second"])


def evaluate(engine, board):
    lines = engine.analyse(board, chess.engine.Limit(time=.075),
                           multipv=board.legal_moves.count())
    return {line["pv"][0].uci(): line["score"].pov(board.turn).score(mate_score=100000)
            for line in lines if line.get("pv") and "score" in line}


def plausibility(board, uci, prior, loss):
    move = chess.Move.from_uci(uci)
    pawn = board.piece_type_at(move.from_square) == chess.PAWN
    advanced = chess.square_rank(move.to_square) if board.turn else 7-chess.square_rank(move.to_square)
    # A tempting attacking move can overlook a threat to another piece.
    threat = any(board.is_attacked_by(not board.turn, sq)
                 for sq in chess.scan_forward(board.occupied_co[board.turn] &
                                              (board.rooks | board.queens) & ~chess.BB_SQUARES[move.from_square]))
    bonus = (.65*board.is_capture(move) + .4*board.gives_check(move)
             + .55*(pawn and advanced >= 4) + .35*threat)
    return math.exp(.75*prior + bonus - (loss-150)/180)


@dataclass
class Budget:
    remaining: int
    horizon: float
    rng: random.Random
    seen: dict = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)

    @classmethod
    def draw(cls, tier, seed):
        # The reference supplies means only. Use a Poisson count with that mean.
        stats = STATS[tier]
        rng = random.Random("budget-v1:" + seed)
        count, product = 0, rng.random()
        while product > math.exp(-stats["blunders"]):
            product *= rng.random()
            count += 1
        plies = stats["accuracy"]["overall"]["plies"] / stats["games"]
        return cls(count, (plies-10)/2, rng)

    def override(self, board, scores, priors):
        key = tuple(board.fen().split()[:4])
        with self.lock:
            if key not in self.seen:
                move = None
                if self.remaining and board.ply() >= 10 and scores:
                    best = max(scores.values())
                    slots = max(1, self.horizon - (board.ply()-10)//2)
                    if abs(best) <= 800 and self.rng.random() < self.remaining/slots:
                        choices = [u for u in scores if u in priors and 150 <= best-scores[u] <= 400]
                        if choices:
                            weights = [plausibility(board, u, priors[u], best-scores[u]) for u in choices]
                            move = self.rng.choices(choices, weights)[0]
                            self.remaining -= 1
                self.seen[key] = move
            return self.seen[key], self.remaining
