"""Measure own moves to mate against a lone king that seeks the center."""
import random

import chess

from src.bot import Bot


def play(player, fen, seed, limit=25):
    board = chess.Board(fen)
    rng = random.Random(seed)

    def escape(move):
        y, x = divmod(move.to_square, 8)
        return board.is_capture(move), min(x, y, 7-x, 7-y), rng.random()

    while board.ply() < 2 * limit and not board.is_game_over(claim_draw=True):
        if board.turn:
            # Against a bare king review returns the tactical policy unchanged.
            moves, weights = player.bullet_net.policy(board, .12)
            move = rng.choices(moves, weights)[0]
        else:
            move = max(board.legal_moves, key=escape)
        board.push(move)
    if board.is_checkmate() and not board.turn:
        return (board.ply() + 1) // 2
    return limit + 1


if __name__ == '__main__':
    player = Bot('caruana', 1)
    try:
        for fen in ('8/8/8/4k3/8/8/R6R/4K3 w - - 0 1',
                    '8/8/8/4k3/8/8/Q6R/4K3 w - - 0 1',
                    '8/8/8/4k3/8/P7/7Q/4K3 w - - 0 1'):
            results = [play(player, fen, seed) for seed in range(12)]
            print(fen, results, 'mean with failures scored as 26', sum(results) / len(results))
    finally:
        player.close()
