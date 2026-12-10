"""Complete-position native context ablation with parent-enforced chess clocks.

Worker inference cannot run past a flag: the parent kills the worker on expiry.
Technical failures and safety caps are unfinished games, never fabricated wins.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
import math
import multiprocessing as mp
from pathlib import Path
import time

import chess
import chess.pgn


CONTROLS = {'bullet': (60., 0.), 'blitz': (180., 2.), 'rapid': (600., 5.), 'classical': (1800., 30.)}


@dataclass
class Clocks:
    initial: float
    increment: float

    def __post_init__(self):
        if not math.isfinite(self.initial) or self.initial <= 0 or not math.isfinite(self.increment) or self.increment < 0:
            raise ValueError('invalid clock control')
        self.remaining = {False: self.initial, True: self.initial}

    def charge(self, side, elapsed):
        if not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError('invalid elapsed time')
        self.remaining[side] -= elapsed
        if self.remaining[side] <= 0:
            self.remaining[side] = 0.
            return False
        self.remaining[side] += self.increment
        return True


def flag_result(board, loser):
    # Explicit benchmark rule. python-chess's insufficient-material detection
    # is conservative and does not prove every possible dead position.
    if board.has_insufficient_material(not loser):
        return '1/2-1/2'
    return '0-1' if loser else '1-0'


def _worker(pipe, checkpoint, mode, comparison='mode_context'):
    try:
        from dataclasses import replace
        from research.v6_independent.foundation_loader import load
        from tal.v11_policy import Tal11
        from tal.v10_policy import Tal10
        from chessds_dsc.predictor import PositionInput
        ref = load(checkpoint, 'dsc-150m', threads=2)
        ref.net.predict_batch([PositionInput(chess.Board(), time_control=m) for m in ('classical', mode)])
        if comparison == 'v10':
            models = {'classical_context': Tal10(ref), 'mode_context': Tal11(ref)}
        else:
            models = {'classical_context': Tal11(ref), 'mode_context': Tal11(ref)}
            for name, model in models.items():
                model.policies[mode].condition_mode = name == 'mode_context'
        pipe.send({'ready': True})
        while True:
            command = pipe.recv()
            if command is None:
                break
            history, name, remaining, seed = command
            board = chess.Board()
            for u in history:
                board.push_uci(u)
            model = models[name]
            search = model.policies[mode]
            original = search.profile
            # Identical explicit clock allocation for both controls. It is not
            # a learned Tal timing distribution.
            search.profile = replace(original, soft_seconds=max(.001, min(original.soft_seconds, remaining/20)))
            try:
                move = model.select(board, mode, seed)
            finally:
                search.profile = original
            pipe.send({'move': move, 'source': model.last_source, 'depth': model.last_stats.get('depth')})
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        try:
            pipe.send({'error': type(exc).__name__+': '+str(exc)})
        except (BrokenPipeError, EOFError):
            pass
    finally:
        pipe.close()


def play(checkpoint, mode, conditioned_white, max_seconds, max_plies=600, *, _worker_target=_worker,
         comparison='mode_context', prefix=(), seed_tag=''):
    if comparison not in ('mode_context', 'v10'):
        raise ValueError('unknown arena comparison')
    ctx = mp.get_context('spawn')
    parent, child = ctx.Pipe()
    args = (child, str(checkpoint), mode) if comparison == 'mode_context' else (child, str(checkpoint), mode, comparison)
    process = ctx.Process(target=_worker_target, args=args)
    process.start()
    child.close()
    initial, increment = CONTROLS[mode]
    clock = Clocks(initial, increment)
    board, rows = chess.Board(), []
    for san in prefix:
        board.push_san(san)
    game = chess.pgn.Game.from_board(board)
    candidate_name = 'Tal v11' if comparison == 'v10' else 'Mode context'
    baseline_name = 'Tal v10' if comparison == 'v10' else 'Classical context'
    game.headers.update(Event='Tal v11 clocked context ablation', TimeControl=f'{int(initial)}+{int(increment)}',
                        White=candidate_name if conditioned_white else baseline_name,
                        Black=baseline_name if conditioned_white else candidate_name)
    node, result, reason, error = game.end(), '*', 'safety_cap', None
    seed = hashlib.sha256(('tal11-clock-v1:'+mode+':'+seed_tag).encode()).hexdigest()[:32]
    started = None
    try:
        if not parent.poll(60):
            raise RuntimeError('worker warmup exceeded 60 seconds')
        warm = parent.recv()
        if not warm.get('ready'):
            raise RuntimeError(warm.get('error', 'worker not ready'))
        started = time.monotonic()
        while len(board.move_stack) < max_plies:
            end = board.outcome(claim_draw=False)
            if end:
                result, reason = end.result(), end.termination.name
                break
            available_wall = max_seconds-(time.monotonic()-started)
            if available_wall <= 0:
                break
            side = board.turn
            name = 'mode_context' if side == conditioned_white else 'classical_context'
            before = time.monotonic()
            parent.send(([m.uci() for m in board.move_stack], name, clock.remaining[side], seed))
            wait = min(clock.remaining[side], available_wall)
            if not parent.poll(wait):
                if wait < clock.remaining[side]:
                    reason = 'wall_safety_cap'
                else:
                    clock.charge(side, clock.remaining[side])
                    result, reason = flag_result(board, side), 'flag_fall'
                break
            choice = parent.recv()
            elapsed = time.monotonic()-before
            if not clock.charge(side, elapsed):
                result, reason = flag_result(board, side), 'flag_fall'
                break
            if 'error' in choice:
                raise RuntimeError(choice['error'])
            move = chess.Move.from_uci(choice['move'])
            if move not in board.legal_moves:
                raise ValueError('illegal clock-arena move')
            rows.append({'ply': len(board.move_stack), 'side': side, 'policy': name, 'move': move.uci(),
                         'fen': board.fen(), 'elapsed_s': elapsed, 'remaining_s': clock.remaining[side],
                         'source': choice['source'], 'depth': choice['depth']})
            board.push(move)
            node = node.add_variation(move)
            node.set_clock(clock.remaining[side])
        end = board.outcome(claim_draw=False)
        if result == '*' and end:
            result, reason = end.result(), end.termination.name
    except Exception as exc:
        result, reason, error = '*', 'technical_failure', type(exc).__name__+': '+str(exc)
    finally:
        if process.is_alive():
            process.terminate()
        process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
        parent.close()
    game.headers['Result'] = result
    game.headers['Termination'] = reason
    record = {'protocol': 'tal11-clock-ablation-v1', 'mode': mode, 'conditioned_white': conditioned_white,
              'comparison': comparison, 'prefix_plies': len(prefix), 'seed_tag': seed_tag,
              'initial_s': initial, 'increment_s': increment, 'result': result, 'termination': reason,
              'plies': len(board.move_stack), 'remaining_s': clock.remaining, 'decisions': rows,
              'elapsed_s': time.monotonic()-started if started else None, 'error': error,
              'limits': [('Frozen v10 versus current v11, no trained adapter.' if comparison == 'v10' else
                          'Same current v11 search on both sides; context is the intended difference. No trained adapter.'),
                         'Startup/warmup excluded; move clocks include inference, history replay and local IPC, not network/phone latency.',
                         'Automatic endings only; optional claims are not forced. Clock allocation is an explicit heuristic.',
                         'Timeout draw rule uses conservative python-chess insufficient-material detection.',
                         'Caps and technical failures remain unfinished. No Elo or detector inference.']}
    return record, str(game).rstrip()+'\n'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--mode', choices=tuple(CONTROLS), required=True)
    p.add_argument('--output', type=Path, default=Path('research/v11/clock-ablation-v1'))
    p.add_argument('--max-game-seconds', type=int, default=900)
    args = p.parse_args()
    if not 30 <= args.max_game_seconds <= 1800:
        p.error('safety cap must be 30..1800 seconds')
    args.output.mkdir(parents=True, exist_ok=True)
    for side in chess.COLORS:
        path = args.output/(args.mode+'-'+('white' if side else 'black'))
        if path.with_suffix('.json').exists():
            raise ValueError('refusing to overwrite an existing frozen game')
        record, pgn = play(args.checkpoint, args.mode, side, args.max_game_seconds)
        path.with_suffix('.json').write_text(json.dumps(record, separators=(',', ':'))+'\n')
        path.with_suffix('.pgn').write_text(pgn)
        print(json.dumps({k: v for k, v in record.items() if k != 'decisions'}), flush=True)


if __name__ == '__main__':
    main()
