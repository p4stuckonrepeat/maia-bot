"""The playing bot: player network + the player's own opening habits + Stockfish safety check."""
from statistics import NormalDist
import json, math, os, platform, random, sys, threading
import chess, chess.engine, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from practice_rules import (
    book_distribution, bullet_pressure, decision_delay, finish_mate,
    plan_weights, positional_choices, practice_delay, practice_loss, quiet_return,
)
from encoding import History, legal_indices, planes
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def stockfish_path():
    if os.environ.get('STOCKFISH'): return os.environ['STOCKFISH']
    s = platform.system(); arm = platform.machine().lower() in ('arm64', 'aarch64')
    key = {'Windows': 'windows', 'Darwin': 'macos'}.get(s, 'ubuntu')
    found = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(ROOT, 'engines')) for f in fs
             if f.startswith('stockfish-'+key) and not f.endswith(('.tar', '.zip', '.gz'))]
    if key == 'macos' and arm: found = [f for f in found if 'apple' in f] or found
    if not found: raise FileNotFoundError('Stockfish not found under '+os.path.join(ROOT, 'engines'))
    return found[0]

def winprob(cp): return 1/(1+math.exp(-0.00368208*max(-1500, min(1500, cp))))   # Lichess formula
def score_wp(s): return winprob(s.score(mate_score=10000))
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
    def __init__(s, name, threads=2, seed=None, **override):
        import onnxruntime as ort
        s.cfg = json.load(open(os.path.join(ROOT, 'bots', name, 'config.json'))); s.cfg.update(override)
        d = os.path.join(ROOT, 'bots', name); o = ort.SessionOptions(); o.intra_op_num_threads = threads; o.inter_op_num_threads = 1
        s.net = ort.InferenceSession(os.path.join(d, 'net.onnx'), o, providers=['CPUExecutionProvider'])
        s.book = json.load(open(os.path.join(d, 'book.json'))) if s.cfg.get('book_alpha') else {}
        t = os.path.join(d, 'time.json'); s.time = TimeModel(json.load(open(t))) if os.path.exists(t) else None
        s.opening_draws = {}
        s.rng = random.Random(seed); s.lock = threading.Lock(); s.sf = None; s.start_sf(threads)
    def start_sf(s, threads):
        s.sf = chess.engine.SimpleEngine.popen_uci(stockfish_path()); s.sf.configure({'Threads': 1, 'Hash': 32})
    def close(s):
        try: s.sf.quit()
        except Exception: pass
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

    def choose(s, h, clock=None, base=None, opp_last=None, practice=False, pace=None, opponent_clock=None,
               estimate_pressure=False):
        """-> move, info. info['think'] is the human-like thinking time in seconds."""
        with s.lock:
            b = h.board; ms, p, known = s.policy(h); c = s.cfg
            ent = float(-(p*np.log(p+1e-12)).sum()); order = np.argsort(-p)
            cand = [i for i in order[:c['candidates']] if p[i] > c.get('min_p', .005)] or [order[0]]
            w = np.log(p[cand]+1e-12); wp = None
            pressure = 0.
            beta = c['beta']
            if beta > 0 and 'scramble_beta' in c and clock is not None:
                if practice and base <= 120:
                    remaining = None if estimate_pressure else clock / base
                    pressure = bullet_pressure(b.ply(), remaining)
                else:
                    pressure = float(clock < base * c['scramble_below'])
                # Equal steps in pressure reduce search influence proportionally.
                beta *= (c['scramble_beta'] / beta) ** pressure
            uncertainty = min(1., max(0., ent-1.))
            beta *= 1 - uncertainty*(1-c.get('uncertain_beta_scale', 1))
            w *= 1 - pressure * uncertainty * c.get('pressure_flatten', 0)
            if len(cand) > 1 and beta > 0:
                r = s.sf.analyse(b, chess.engine.Limit(nodes=c['nodes']), multipv=len(cand), root_moves=[ms[i] for i in cand], game=id(h))
                e = {x['pv'][0]: score_wp(x['score'].pov(b.turn)) for x in r if 'pv' in x}
                lo = min(e.values()) if e else 0
                wp = np.array([e.get(ms[i], lo) for i in cand])
                loss = practice_loss(wp) if practice else wp.max() - wp
                w -= beta * loss
            q = np.exp(w-w.max()); q[q < c.get('cutoff', .02)] = 0; q /= q.sum()
            if not practice and wp is not None and known and b.ply() < 20 and c.get('book_discount'):
                q = book_distribution(q, wp, beta, c['book_discount'], c['book_margin'])
            if practice and not known and wp is not None and b.ply() >= 16:
                q = positional_choices(b, [ms[k] for k in cand], q, wp,
                                       c.get("quiet_exponent", 1.))
            # Downweight optional exchanges only when a comparable quiet option
            # survived the original cutoff. Preserve forcing and tactical moves.
            if wp is not None and b.ply() >= 20 and not b.is_check():
                quiet = any(q[j] and not b.is_capture(ms[k]) and wp[j]>=wp.max()-.02
                            for j,k in enumerate(cand))
                if quiet:
                    for j,k in enumerate(cand):
                        move = ms[k]
                        recapture = b.move_stack and b.peek().to_square == move.to_square
                        if b.is_capture(move) and not recapture and not move.promotion and not b.gives_check(move):
                            q[j] *= c.get('optional_capture_weight', 1.)
                    q /= q.sum()
            if wp is not None and c.get('attack_weight') and b.ply() >= 12:
                from sacrifice import sacrifice
                zone = chess.BB_KING_ATTACKS[b.king(not b.turn)]
                side = b.turn
                def pressure_count():
                    return sum(b.is_attacked_by(side, square) for square in chess.scan_forward(zone))
                initial = pressure_count()
                for j,k in enumerate(cand):
                    if not q[j] or wp[j] < wp.max()-.06:
                        continue
                    move = ms[k]
                    if sacrifice(b, move):
                        q[j] *= c['sacrifice_weight']
                    # Use the pre-move phase. Only prefer extra king pressure
                    # when the line is also close to the best candidate.
                    close = b.ply() >= 20 and wp[j] >= wp.max() - c.get('attack_margin', 0.)
                    b.push(move)
                    try:
                        if pressure_count() > initial:
                            q[j] *= c.get('close_attack_weight', c['attack_weight']) if close else c['attack_weight']
                    finally:
                        b.pop()
                q /= q.sum()
            # Keep a quiet plan when a similarly good alternative exists.
            # Leave defensive resources and endgame manoeuvres alone.
            if practice and wp is not None and wp.max() >= .48 and len(b.piece_map()) > 12:
                for j,k in enumerate(cand):
                    if q[j] and quiet_return(b, ms[k]) and any(
                        n != j and q[n] >= .25*q[j] and wp[n] >= wp[j]-.015
                        for n in range(len(cand))
                    ):
                        q[j] = 0.
                        q /= q.sum()
                        break
            if (practice and c.get("plan_weight") and wp is not None and pressure < 1
                    and base is not None and base <= 120 and clock is not None
                    and not known):
                strength = 1 + (1 - pressure) * (c["plan_weight"] - 1)
                q = plan_weights(b, [ms[k] for k in cand], q, wp, strength)
            if practice and b.ply() < 2 and known:
                u = s.opening_draw(book_key(b))
                i = cand[min(int(np.searchsorted(q.cumsum(), u, side='right')), len(cand)-1)]
            else:
                i = cand[s.rng.choices(range(len(cand)), q)[0]]
            if c.get('finish_mate'):
                i = ms.index(finish_mate(b, ms[i]))
            m = ms[i]
            info = dict(p=float(p[i]), entropy=ent, known=int(known), wp=None if wp is None else float(wp.max()))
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
            if practice and clock and clock > 5 and info['wp'] is not None:
                info['resign'] = s.should_resign(b, info['wp'], opponent_clock)
            return m, info


    def should_resign(s, board, candidate_wp, opponent_clock):
        """Check unrestricted roots before conceding. Never infer a missing rival clock."""
        threshold = s.cfg.get('resign_cp')
        eligible = (threshold is not None and isinstance(opponent_clock, (int, float))
                    and opponent_clock > 5 and candidate_wp < winprob(-threshold))
        if not eligible and candidate_wp >= .015:
            return False
        first = s.sf.analyse(board, chess.engine.Limit(nodes=8000))['score'].pov(board.turn)
        if first.is_mate() and -8 <= first.mate() <= -2:
            return True
        if not eligible or first.score(mate_score=10000) > -threshold or board.can_claim_draw():
            return False
        second = s.sf.analyse(board, chess.engine.Limit(nodes=24000))['score'].pov(board.turn)
        return second.score(mate_score=10000) <= -threshold
