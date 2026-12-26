"""Replay held-out Caruana decisions against the revision 13 and current samplers.

Both use the current proposals and shortlist. Only the review differs.

Run from the repo root with python players/audit_bullet_curve.py ARCHIVE_DIR.
Uses the same monthly files as prepare_bullet.py. No external engine.
"""
import argparse
from collections import defaultdict
from hashlib import sha256
import io
import json
from multiprocessing import Pool
from pathlib import Path
import random
from unittest.mock import patch

import chess.pgn
import numpy as np

from src.bot import Bot, History, book_key
import bullet_search
from bullet_search import child, predict
from encoding import legal_indices


def sample_games(folder, spread, alternate):
    groups = defaultdict(list)
    for path in sorted(folder.glob('*.json')):
        for record in json.loads(path.read_text()):
            game_id = record['url'].split('/')[-1]
            if int(sha256(game_id.encode()).hexdigest(), 16) % 10 != 0:
                continue
            opponent = 'white' if record['black']['username'].lower() == 'fabianocaruana' else 'black'
            rating = record[opponent]['rating']
            group = 'below 2700' if rating < 2700 else '2700-2999' if rating < 3000 else '3000+'
            groups[group].append((group, game_id, record['pgn']))
    for games in groups.values():
        random.Random(72).shuffle(games)
        for game in games[:10 if spread else 50]:
            yield (*game, spread, alternate)


def initialize():
    global player
    player = Bot('caruana', threads=1)


def evaluate_v13(bot, history, moves, deep):
    """Frozen two-reply baseline for comparison with the expanded v14 review."""
    branches = [child(history, move) for move in moves]
    expected, logits = predict(bot.net, branches, deep)
    scores = 1 - expected
    continuations, parents = [], []
    for i, branch in enumerate(branches):
        board = branch.board
        if board.is_checkmate():
            scores[i] = 1.
        elif (board.is_stalemate() or board.is_insufficient_material() or board.is_fifty_moves()
              or branch.seen[board._transposition_key()] >= 3):
            scores[i] = .5
        elif deep:
            parents.append(i)
    for i in sorted(parents, key=lambda i: -scores[i])[:2]:
        if scores[i] < scores.max() - .09:
            break
        branch = branches[i]
        replies, indices = legal_indices(branch.board, bot.cfg['king_takes_rook'])
        reply = replies[np.argmax(logits[i, indices])]
        continuations.append((i, child(branch, reply)))
    if continuations:
        replies, _ = predict(bot.net, [branch for _, branch in continuations])
        for (i, branch), value in zip(continuations, replies):
            board = branch.board
            if board.is_checkmate():
                scores[i] = 0.
            else:
                if board.is_game_over() or branch.seen[board._transposition_key()] >= 3:
                    value = .5
                # A plausible refutation matters more than a cooperative reply.
                scores[i] += (.65 if value < scores[i] else .2) * (value - scores[i])
    return scores


def compare(history, move, seconds):
    board = history.board
    moves, instinct, raw = player.bullet_net.policy(board, seconds / 60, include_raw=True)
    familiar = board.ply() < 16 and book_key(board) in player.bullet_net.continuations
    original = bullet_search.player_weights
    captured = []

    def paired(prior, scores, pressure, confidence, strategic, ending):
        # No extra evaluation for shallow reviews, which share root scores.
        if evaluated.call_args.kwargs["deep"]:
            old_scores = evaluate_v13(*evaluated.call_args.args, deep=True)
        else:
            old_scores = scores
        phase = ending * (1. - .55 * pressure)
        style = prior ** (.42 - .12 * pressure)
        style *= (strategic + .0001) ** (.40 + .34 * confidence)
        technique = phase * (1. - pressure * (1. - confidence))
        style = style ** (1. - technique) * prior ** (1.25 * technique)
        captured.append(bullet_search.sample_weights(style, old_scores, pressure, phase, technique))
        return original(prior, scores, pressure, confidence, strategic, ending)

    evaluate = bullet_search.evaluate
    with patch.object(bullet_search, 'player_weights', paired), \
         patch.object(bullet_search, 'evaluate', wraps=evaluate) as evaluated:
        result = bullet_search.review(player, history, moves, instinct, seconds, familiar, raw)
    if not captured:
        return None  # Only compare reviewed moves. Lone-king endings use a separate policy.
    shortlist = evaluated.call_args.args[2]
    choices = list(dict.fromkeys(shortlist + [move]))
    # One-ply expected points, using the same network as the selector.
    # This is an internal diagnostic, not a Chess.com accuracy score.
    values = player.continuation_scores(history, choices)
    losses = 100. * (values.max() - values)
    observed = losses[choices.index(move)]
    losses = losses[:len(shortlist)]
    new = result[[moves.index(m) for m in shortlist]]
    old = captured[0]
    return np.array([observed, old @ losses, new @ losses,
                     observed >= 5, old @ (losses >= 5), new @ (losses >= 5)])


def replay(item):
    group, game_id, pgn, spread, alternate = item
    game = chess.pgn.read_game(io.StringIO(pgn))
    if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
        return []
    white = game.headers['White'].lower() == 'fabianocaruana'
    board, clock, positions = game.board(), 60., []
    for node in game.mainline():
        if board.turn == white:
            if board.ply() >= 12 and clock > 3 and board.legal_moves.count() > 1:
                positions.append((board.copy(stack=7), clock, node.move))
            if node.clock() is not None:
                clock = node.clock()
        board.push(node.move)
    rows = []
    if not spread:
        rng = random.Random(game_id)
        first = rng.sample(positions, min(3, len(positions)))
        if alternate:
            remaining = [row for row in positions if row not in first]
            positions = rng.sample(remaining, min(3, len(remaining)))
        else:
            positions = first
    for board, clock, move in positions:
        history = History(board.root())
        for previous in board.move_stack:
            history.push(previous)
        modes = [('estimated', 60 * player.estimated_remaining(board.ply()))]
        if not spread:
            modes.append(('clock', clock))
        for mode, seconds in modes:
            metrics = compare(history, move, seconds)
            if metrics is not None:
                rows.append((mode, group, metrics))
                if not spread and board.ply() >= 66:
                    rows.append((mode + '-late', group, metrics))
    if spread and rows:
        # Keep each game's weight equal, independent of how long it lasted.
        return [('game', group, np.mean([r[2] for r in rows], axis=0))]
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--workers', type=int, default=1)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--alternate', action='store_true',
                       help='Sample three other eligible turns per game, excluding the original sample')
    modes.add_argument('--spread', action='store_true',
                        help='Average all reviewed turns per game with estimated clocks, ten games per group')
    args = parser.parse_args()
    groups = defaultdict(list)
    with Pool(args.workers, initializer=initialize) as pool:
        for rows in pool.imap(replay, sample_games(args.folder, args.spread, args.alternate)):
            for mode, group, metrics in rows:
                groups[mode, group].append(metrics)
                groups[mode, 'all'].append(metrics)
    print('mode, opponent, count, mean loss (human/v13/current), fraction losing >=5 points (human/v13/current)')
    for key, rows in sorted(groups.items()):
        print(*key, len(rows), np.round(np.mean(rows, axis=0), 4))

        if args.spread:
            print('Game mean loss, 10th/50th/90th percentiles, columns human/v13/current')
            print(np.round(np.percentile(np.array(rows)[:, :3], [10, 50, 90], axis=0), 3))
