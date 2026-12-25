"""Player networks, personal repertoires and practice move selection."""
from copy import copy
from statistics import NormalDist
from pathlib import Path
import json, math, os, random, sys, threading
import chess
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from practice_rules import (
    bullet_choices, bullet_pressure, decision_delay, finish_mate,
    plan_weights, positional_choices, practice_delay, quiet_return, avoid_mate_in_one,
)
from encoding import History, legal_indices, planes
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def book_key(b): return ' '.join(b.fen().split()[:4])

class TimeModel:
    """log(think time) = linear model + residual drawn from the player's real residuals."""
    def __init__(s, d): s.d = d
    @staticmethod
    def features(clock_frac, ply, entropy, recapture, check, nlegal, known, opp_last_frac):
        lc = math.log(max(clock_frac, .003)); p = min(ply, 120)/40
        return [1, lc, lc*lc, p, p*p, float(ply < 10), entropy, float(recapture), float(check), float(nlegal <= 2),
                float(known), math.log(max(opp_last_frac, .0005))]
    @staticmethod
    def bucket(phase, clock, base, recapture):
        stage = ('pressure' if clock < base*.25 else phase) if phase else 'legacy'
        return stage + str(int(recapture))

    def timed_turn(s, f, base, clock, rng, phase, previous=None):
        """Keep pace local to the game. One uniform draw preserves the move RNG stream."""
        normal = NormalDist()
        u = rng.random()
        z = normal.inv_cdf(max(1e-12, u))
        rho = s.d.get('pace_rho', 0.)
        if isinstance(previous, (int, float)) and abs(previous) <= 8 and rho:
            z = rho*previous + math.sqrt(1-rho*rho)*z
            u = normal.cdf(z)
        group = s.bucket(phase, clock, base, f[7])
        fallback = s.d.get('by_recapture', {}).get(str(int(f[7])), s.d['resid'])
        q = s.d.get('pace_groups', {}).get(group, fallback)
        index = u*(len(q)-1)
        i = int(index)
        residual = q[i]+(q[min(i+1, len(q)-1)]-q[i])*(index-i)
        seconds = math.exp(float(np.dot(s.d['w'], f))+residual)*base*s.d.get('scale', 1)
        floor = 0. if clock < base*.1 else .1
        return min(clock*.35, max(floor, seconds-s.d.get('offset', 0.))), z

    def delay(s, f, base, clock, rng):
        return s.timed_turn(f, base, clock, rng, None)[0]

class Bot:
    def __init__(s, name, threads=2, seed=None, bullet_engine=None, **override):
        import onnxruntime as ort
        directory = Path(ROOT) / 'bots' / name
        s.cfg = json.loads((directory / 'config.json').read_text())
        s.cfg.update(override)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        s.net = ort.InferenceSession(str(directory / 'net.onnx'), options, providers=['CPUExecutionProvider'])
        s.book = json.loads((directory / 'book.json').read_text()) if s.cfg.get('book_alpha') else {}
        timing = directory / 'time.json'
        s.time = TimeModel(json.loads(timing.read_text())) if timing.exists() else None
        from bullet_net import BulletNet
        s.bullet_net = BulletNet(Path(ROOT) / 'bullet' / name / 'net.onnx') if name == 'caruana' else None
        from bullet_search import BulletSearch
        s.search = BulletSearch(bullet_engine) if bullet_engine and name == "caruana" else None
        s.player = name
        s.opening_draws = {}
        s.rng = random.Random(seed); s.lock = threading.Lock()

    def close(s):
        """Release the ONNX session for callers managing a player's lifetime."""
        with s.lock:
            if s.search:
                s.search.close()
            s.net = None

    def policy(s, h):
        bb, me = h.record(); ms, ix = legal_indices(h.board, s.cfg['king_takes_rook'])
        z = s.net.run(None, {'x': planes(bb[None], me[None])})[0][0][ix].astype(np.float64)
        z -= z.max(); lp = z/s.cfg['temperature']; p = np.exp(lp-lp.max()); p /= p.sum()
        n = np.zeros(len(ms)); bk = s.book.get(book_key(h.board), {})
        if bk:
            for i, m in enumerate(ms): n[i] = bk.get(m.uci(), 0)
            a = s.cfg['book_alpha']; p = (n+a*p)/(n.sum()+a)
        return ms, p, n.sum()
    def opening_draw(s, key):
        """Pair consecutive visits half a CDF apart. Each draw is marginally uniform."""
        u = s.rng.random()
        if key in s.opening_draws:
            return s.opening_draws.pop(key)
        s.opening_draws[key] = (u + .5) % 1
        return u

    def continuation_scores(self, history: History, moves: list[chess.Move]) -> np.ndarray:
        """Score the next boards in one batch using the player network's WDL head."""
        records = []
        for move in moves:
            child = copy(history)
            child.board = history.board.copy(stack=False)
            child.snaps = history.snaps[-7:]
            child.seen = history.seen.copy()
            child.push(move)
            records.append(child.record())
        boards, metadata = map(np.stack, zip(*records))
        logits = self.net.run(['v'], {'x': planes(boards, metadata)})[0].astype(np.float64)
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        # The opponent is now on move, so their loss is our win.
        return probabilities[:, 2] + .5 * probabilities[:, 1]

    def review(self, history, moves, probabilities, remaining):
        """Screen Bullet suggestions for large positional losses, keeping close choices."""
        if (history.board.ply() < 6 or remaining <= .05
                or history.board.occupied_co[not history.board.turn].bit_count() == 1):
            return probabilities
        # The Bullet policy supplies every candidate. Batch the most plausible
        # continuations and use only the existing network's position output.
        order = np.argsort(-probabilities)
        limit = 2 if remaining < .18 else 4
        indices = [i for i in order[:limit] if probabilities[i] >= .002]
        if len(indices) < 2:
            return probabilities
        scores = self.continuation_scores(history, [moves[i] for i in indices])
        if not np.isfinite(scores).all():
            return probabilities
        # Keep close alternatives in their original proportions. Give a clear
        # positional escape enough weight to overcome a strong but losing prior.
        gap = scores.max() - scores
        loss = np.maximum(0., gap - .025)
        penalty = 26. * loss + 18. * np.maximum(0., gap - .10)
        weights = np.zeros_like(probabilities)
        weights[indices] = probabilities[indices] * np.exp(-penalty)
        return weights / weights.sum()

    def choose(s, h, clock=None, base=None, opp_last=None, practice=False, pace=None, opponent_clock=None,
               estimate_pressure=False, control=None):
        """-> move, info. info['think'] is the human-like thinking time in seconds."""
        with s.lock:
            bullet = practice and s.player == "caruana" and (
                control == "bullet" if control else bool(base and base <= 120))
            if bullet:
                if estimate_pressure or clock is None or not base:
                    # Median clock fractions every ten plies in the training split.
                    remaining = float(np.interp(h.board.ply(), range(0, 101, 10),
                        [1., .973, .917, .830, .723, .606, .490, .385, .305, .238, .118]))
                else:
                    remaining = min(1., max(0., clock / base))
                moves, probs = s.bullet_net.policy(h.board, remaining)
                board = h.board
                familiar = board.ply() < 16 and book_key(board) in s.bullet_net.continuations
                searched = None
                attempted = bool(s.search and len(moves) > 1)
                if attempted:
                    seconds = remaining * (base or 60)
                    searched = s.search.review(board, moves, probs, seconds, familiar)
                weights = searched if searched is not None else s.review(h, moves, probs, remaining)
                index = s.rng.choices(range(len(moves)), weights=weights)[0]
                move, info = s._result(board, moves, weights, index, 0, clock, base, opp_last, pace, practice,
                                       familiar, float(probs[index]))
                info.update(search_calls=int(attempted), uses_stockfish=searched is not None)
                return move, info
            b = h.board; ms, p, known = s.policy(h); c = s.cfg
            ent = float(-(p*np.log(p+1e-12)).sum()); order = np.argsort(-p)
            cand = [i for i in order[:c['candidates']] if p[i] > c.get('min_p', .005)] or [order[0]]
            w = np.log(p[cand]+1e-12)
            bullet = practice and s.player == "caruana" and (
                control == "bullet" if control else bool(base and base <= 120))
            pressure = 0.
            if 'scramble_below' in c and clock is not None and base:
                if practice and base <= 120:
                    remaining = None if estimate_pressure else clock / base
                    pressure = bullet_pressure(b.ply(), remaining)
                else:
                    pressure = float(clock < base * c['scramble_below'])
            uncertainty = min(1., max(0., ent-1.))
            w *= 1 - pressure * uncertainty * c.get('pressure_flatten', 0)
            q = np.exp(w - w.max())
            q[q < c.get('cutoff', .02)] = 0
            q /= q.sum()
            moves = [ms[k] for k in cand]
            # Limit style bonuses to moves the player network already considers plausible.
            comparable = q >= q.max() * .25
            if len(cand) > 1 and not known:
                if practice and b.ply() >= 16:
                    q = positional_choices(b, moves, q, comparable, c.get('quiet_exponent', 1.))
                if not bullet and b.ply() >= 20 and not b.is_check():
                    quiet = any(comparable[j] and not b.is_capture(m) and not b.gives_check(m)
                                for j, m in enumerate(moves))
                    if quiet:
                        for j, move in enumerate(moves):
                            if (comparable[j] and b.is_capture(move) and not move.promotion
                                    and not b.gives_check(move)
                                    and (not b.move_stack or b.peek().to_square != move.to_square)):
                                q[j] *= c.get('optional_capture_weight', 1.)
                if c.get('attack_weight') and b.ply() >= 12:
                    from sacrifice import sacrifice
                    side = b.turn
                    zone = chess.BB_KING_ATTACKS[b.king(not side)]
                    def pressure_count():
                        return sum(b.is_attacked_by(side, square) for square in chess.scan_forward(zone))
                    initial = pressure_count()
                    attack_bonus = c['close_attack_weight'] if b.ply() >= 20 else c['attack_weight']
                    for j, move in enumerate(moves):
                        if not comparable[j]:
                            continue
                        if (b.ply() >= 20 and b.piece_type_at(move.from_square) == chess.PAWN
                                and not b.is_capture(move)):
                            q[j] *= c.get('quiet_pawn_weight', 1.)
                        if sacrifice(b, move):
                            q[j] *= c['sacrifice_weight']
                        b.push(move)
                        try:
                            if pressure_count() > initial:
                                q[j] *= attack_bonus
                        finally:
                            b.pop()
                # In close bullet decisions favor following up with the same
                # piece. Run the existing tactical and reversal checks afterward.
                if bullet and b.ply() >= 20 and len(b.move_stack) >= 2:
                    last_square = b.move_stack[-2].to_square
                    for j, move in enumerate(moves):
                        if comparable[j] and move.from_square == last_square and not b.is_capture(move):
                            q[j] *= c.get('continuation_weight', 1.)
                if practice and sum(comparable) > 1 and b.occupied.bit_count() > 12:
                    for j, move in enumerate(moves):
                        if quiet_return(b, move):
                            q[j] = 0.
                            break
                q /= q.sum()
                if practice and c.get('plan_weight') and pressure < 1 and base and base <= 120:
                    strength = 1 + (1 - pressure) * (c["plan_weight"] - 1)
                    q = plan_weights(b, moves, q, comparable, strength)
                if bullet:
                    q = bullet_choices(b, moves, q, pressure)
                    # In the middle confidence band Caruana follows his first
                    # instinct more often on checks and immediate recaptures.
                    first = moves[0]
                    recapture = (b.move_stack and b.is_capture(first)
                                 and first.to_square == b.peek().to_square)
                    if (.5 <= p[cand[0]] < .8 and (recapture or b.gives_check(first))):
                        q[0] *= c.get('forcing_weight', 1.)
                        q /= q.sum()
                if practice:
                    q = avoid_mate_in_one(b, moves, q)
                    active = np.flatnonzero(q)
                    if (not bullet and c.get('position_weight') and b.ply() >= 4
                            and len(active) > 1):
                        scores = s.continuation_scores(h, [moves[j] for j in active])
                        # Soften the overconfident policy while retaining an
                        # independent signal for the consequences of each move.
                        q[active] = q[active] ** c['choice_exponent'] * np.exp(
                            c['position_weight'] * (scores - scores.max()))
                        q /= q.sum()
            if practice and not bullet and b.ply() < 2 and known:
                u = s.opening_draw(book_key(b))
                i = cand[min(int(np.searchsorted(q.cumsum(), u, side='right')), len(cand)-1)]
            else:
                i = cand[s.rng.choices(range(len(cand)), q)[0]]
            if c.get('finish_mate'):
                i = ms.index(finish_mate(b, ms[i]))
            m = ms[i]
            info = dict(p=float(p[i]), entropy=ent, known=int(known), wp=None)
            if s.time and clock is not None:
                rec = bool(b.move_stack) and b.is_capture(m) and b.move_stack[-1].to_square == m.to_square
                f = TimeModel.features(clock/base, b.ply(), ent, rec, b.is_check(), len(ms), known > 2, (base/60 if opp_last is None else opp_last)/base)
                phase = 'opening' if b.ply() < 20 else 'end' if len(b.piece_map()) <= 12 else 'middle'
                info['think'], info['pace'] = s.time.timed_turn(f, base, clock, s.rng, phase, pace)
                info['think'] = decision_delay(info['think'], base, clock, phase,
                                               known > 2, rec, len(ms) == 1, uncertainty, c)
                if practice:
                    info['think'] = practice_delay(info['think'], base, clock, uncertainty,
                                                   len(ms) == 1, rec)
            return m, info

    def _result(s, b, ms, p, i, known, clock, base, opp_last, pace, practice, familiar, instinct):
        c = s.cfg
        ent = float(-(p*np.log(p+1e-12)).sum())
        uncertainty = min(1., max(ent / 1.4, 1 - instinct))
        m = ms[i]
        info = dict(p=float(p[i]), entropy=ent, known=int(known), wp=None)
        if s.time and clock is not None:
            rec = bool(b.move_stack) and b.is_capture(m) and b.move_stack[-1].to_square == m.to_square
            f = TimeModel.features(clock/base, b.ply(), ent, rec, b.is_check(), len(ms), familiar, (base/60 if opp_last is None else opp_last)/base)
            phase = 'opening' if b.ply() < 20 else 'end' if len(b.piece_map()) <= 12 else 'middle'
            info['think'], info['pace'] = s.time.timed_turn(f, base, clock, s.rng, phase, pace)
            info['think'] = decision_delay(info['think'], base, clock, phase,
                                           familiar, rec, len(ms) == 1, uncertainty, c)
            # Recognized lines flow quickly. Pause on a resource the policy
            # would rarely find, even if it is the only sound choice.
            if not rec and len(ms) > 1:
                info['think'] *= .65 if familiar else .8 + .7 * uncertainty
            if practice:
                info['think'] = practice_delay(info['think'], base, clock, uncertainty,
                                               len(ms) == 1, rec)
        return m, info
