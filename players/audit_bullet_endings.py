"""Measure Caruana Bullet conversions against a center-seeking defending king.

Run python players/audit_bullet_endings.py on either revision for paired starts.
The defender takes free material, then prefers central squares away from our king.
This is a technique regression check, not optimal defense or an Elo benchmark.
"""
import random
from statistics import median

import chess

from src.bot import Bot


def starting_board(rng, piece):
    while True:
        board = chess.Board(None)
        for square, symbol in zip(rng.sample(range(64), 3), 'Kk' + piece):
            board.set_piece_at(square, chess.Piece.from_symbol(symbol))
        board.fullmove_number = 52
        if board.is_valid():
            return board


def conversion(bot, board, seed):
    attacker = random.Random(seed)
    defender = random.Random(seed)

    def escape(move):
        square = move.to_square
        rank, file = divmod(square, 8)
        return (board.is_capture(move), min(file, rank, 7 - file, 7 - rank),
                chess.square_distance(square, board.king(chess.WHITE)), defender.random())

    for ply in range(100):
        if board.is_game_over(claim_draw=True):
            return ply if board.is_checkmate() else None
        if board.turn == chess.WHITE:
            # Both versions use this distribution directly against a lone king.
            moves, weights = bot.bullet_net.policy(board, .08)
            move = attacker.choices(moves, weights=weights)[0]
        else:
            move = max(board.legal_moves, key=escape)
        board.push(move)
    return None


if __name__ == '__main__':
    rng = random.Random(91)
    player = Bot('caruana', threads=1, seed=42)
    try:
        for piece in 'QR':
            trials = [conversion(player, starting_board(rng, piece), i) for i in range(60)]
            wins = [plies for plies in trials if plies is not None]
            print(piece, len(wins), 'mates in', len(trials), 'games, median plies',
                  median(wins) if wins else 'n/a')
    finally:
        player.close()
