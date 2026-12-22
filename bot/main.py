"""Maia-3 Lichess bot: accepts challenges and plays them with Maia-3 for one session."""
import argparse
import math
import os
import random
import threading
import time
from dataclasses import dataclass

import chess

from bot.book import Book
from bot.blunder import BlunderConfig, maybe_blunder
from bot.memory import DRAW_CANDIDATE_PLY, DecisionMemory, LineMemory, MemoryConfig, material_cp
from bot.style_memory import StyleMemory
from bot.engine import Guard, Maia
from bot.lichess import Lichess
from bot.mcts import MCTS
from bot.quality import QualityConfig, QualityState
from bot.search import Search
from bot.session import Session, SessionConfig
from bot.settings import Settings
from bot.timing import TimingConfig, is_forced, sample_think_time, wait_for_move


@dataclass
class Decision:
    """Root-policy metadata for the live clock and offline paired audit."""
    complexity: float = 0.
    elo: int = 0
    natural: chess.Move | None = None
    candidates: list[dict] | None = None
    intervention: bool = False
    blunder_fired: bool = False
    policy_loss_cp: int | None = None
    memory: DecisionMemory | None = None
    record: dict | None = None


STANDARD_FEN = chess.STARTING_FEN


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Bot:
    def __init__(self, settings, api, maia, guard, me, book=None):
        self.settings, self.api, self.maia, self.guard, self.me = settings, api, maia, guard, me
        self.book = book or Book()
        self.search = Search(maia)
        self.mcts = MCTS(maia)
        self.lock = threading.Lock()
        self.active = set()     # game ids being played
        self.pending = {}       # challenge id -> accept time (game not started yet)
        self.accepting = True
        self.sending = False
        self.results = []
        self.outgoing = {}      # challenge id -> (bot name, time sent)
        self.cooldown = {}      # bot name -> time we may challenge it again
        self.cancel = threading.Event()
        self.session_changed = threading.Event()
        self.session_rng = random.Random()
        self.blunder_rng = random.Random()
        self.session = Session.draw(SessionConfig.load(self.cfg.get("session", {})), self.session_rng)
        self.quality: dict[tuple[str, bool], QualityState] = {}
        self.lines: dict[tuple[str, bool], LineMemory] = {}
        self.last_decision: dict[tuple[str, bool], tuple] = {}
        self.style_memory = None
        if "memory" in self.cfg:
            self.style_memory = StyleMemory.start(
                self.cfg, self.book.archive or self.book.openings, self.session_rng)
            self.book.style_memory = self.style_memory
        self.last_busy = time.time()

    @property
    def cfg(self):
        return self.settings.cfg

    # ---------- challenges ----------
    def decline_reason(self, ch):
        c = self.cfg["challenges"]
        tc = ch.get("timeControl", {})
        if ch.get("variant", {}).get("key") not in c["variants"]:
            return "variant"
        if tc.get("type") == "unlimited":
            if not c.get("accept_unlimited", False):
                return "timeControl"
        elif tc.get("type") != "clock":
            return "timeControl"
        elif tc["limit"] < c["min_base_seconds"]:
            return "tooFast"
        elif tc["limit"] > c["max_base_seconds"] or tc["increment"] > c["max_increment"]:
            return "tooSlow"
        if ch.get("rated") and not c["accept_rated"]:
            return "casual"
        if not ch.get("rated") and not c["accept_casual"]:
            return "rated"
        is_bot = (ch.get("challenger") or {}).get("title") == "BOT"
        if is_bot and not c["accept_bots"]:
            return "noBot"
        if not is_bot and not c["accept_humans"]:
            return "onlyBot"
        with self.lock:
            now = time.time()
            for cid in [k for k, v in self.pending.items() if now - v > 60]:
                del self.pending[cid]
            reserved = len(self.active) + len(self.pending) + len(self.outgoing) + int(self.sending)
            if (not self.accepting or reserved >= c["max_games"]
                    or not self.session.available(time.monotonic(), reserved)):
                return "later"
        return None

    def on_challenge(self, ch):
        challenger = (ch.get("challenger") or {})
        if challenger.get("id") == self.me:
            return  # a challenge we sent
        reason = self.decline_reason(ch)
        who = f"{challenger.get('name')} ({challenger.get('rating')})"
        tc = ch.get("timeControl", {})
        desc = f"{who} {'unlimited' if tc.get('type') == 'unlimited' else str(tc.get('limit', '?')) + '+' + str(tc.get('increment', '?'))} " \
               f"{'rated' if ch.get('rated') else 'casual'}"
        if reason:
            log(f"declined {desc}: {reason}")
            self.api.decline(ch["id"], reason)
        else:
            # Reserve before network I/O so matchmaking cannot take the last slot.
            with self.lock:
                busy = self.sending or self.outgoing or not self.accepting
                if not busy:
                    self.pending[ch["id"]] = time.time()
            if busy:
                self.api.decline(ch["id"], "later")
                return
            accepted = False
            try:
                accepted = self.api.accept(ch["id"])
                if accepted:
                    log(f"accepted {desc}")
            finally:
                if not accepted:
                    with self.lock:
                        self.pending.pop(ch["id"], None)

    # ---------- events ----------
    def event_loop(self):
        while True:
            try:
                for ev in self.api.stream("/api/stream/event"):
                    t = ev.get("type")
                    if t == "challenge":
                        self.on_challenge(ev["challenge"])
                    elif t in ("challengeCanceled", "challengeDeclined"):
                        cid = ev["challenge"]["id"]
                        with self.lock:
                            self.pending.pop(cid, None)
                            if cid in self.outgoing:
                                name, _ = self.outgoing.pop(cid)
                                self.cooldown[name] = time.time() + 6 * 3600
                                log(f"matchmaking: {name} declined")
                    elif t == "gameStart":
                        g = ev["game"]
                        gid = g.get("gameId") or g.get("id")
                        with self.lock:
                            self.pending.pop(gid, None)
                            self.outgoing.pop(gid, None)
                            if gid in self.active:
                                continue
                            self.active.add(gid)
                        threading.Thread(target=self.play_game, args=(gid,), daemon=True).start()
            except Exception as e:
                log(f"event stream error: {e}")
            log("event stream closed, reconnecting in 5s")
            time.sleep(5)

    # ---------- matchmaking: challenge other bots to rated games when idle ----------
    def matchmaking_loop(self):
        while True:
            remaining = self.session.resume_at - time.monotonic()
            delay = min(remaining, 20) if remaining > 0 else 20
            self.session_changed.wait(delay)
            self.session_changed.clear()
            if self.cancel.is_set():
                return
            try:
                mm = self.cfg.get("matchmaking", {})
                if not mm.get("enabled") or not self.accepting:
                    continue
                now = time.time()
                with self.lock:
                    busy = bool(self.active or self.pending) or not self.session.available(time.monotonic())
                    for cid, (name, t) in list(self.outgoing.items()):
                        if now - t > 60:                      # no answer: cancel, try someone else
                            self.outgoing.pop(cid)
                            self.cooldown[name] = now + 3600
                            self.api.cancel_challenge(cid)
                    waiting = bool(self.outgoing)
                if busy:
                    self.last_busy = now
                    continue
                if waiting or (not self.session.completed and now - self.last_busy < mm.get("idle_seconds", 60)):
                    continue
                speed = mm.get("speed", "blitz")
                lo, hi = mm.get("min_rating", 1900), mm.get("max_rating", 2700)
                cands = []
                for b in self.api.online_bots():
                    name = b.get("username", "")
                    rating = (b.get("perfs", {}).get(speed) or {}).get("rating")
                    if not name or name.lower() == self.me or rating is None or not lo <= rating <= hi:
                        continue
                    if self.cooldown.get(name, 0) > now or name.lower() in [x.lower() for x in mm.get("exclude", [])]:
                        continue
                    cands.append((name, rating))
                if not cands:
                    continue
                name, rating = random.choice(cands)
                with self.lock:
                    if (not self.accepting or self.active or self.pending or self.outgoing
                            or not self.session.available(time.monotonic())):
                        continue
                    self.sending = True
                cid = None
                try:
                    cid, err = self.api.challenge(name, mm.get("limit", 180), mm.get("increment", 2),
                                                  mm.get("rated", True))
                finally:
                    with self.lock:
                        self.sending = False
                        if cid and cid not in self.active:
                            self.outgoing[cid] = (name, now)
                if cid:
                    log(f"matchmaking: challenged {name} ({rating}) {mm.get('limit', 180)}+{mm.get('increment', 2)} "
                        f"{'rated' if mm.get('rated', True) else 'casual'}")
                else:
                    self.cooldown[name] = now + 6 * 3600
                    log(f"matchmaking: could not challenge {name}: {err}")
            except Exception as e:
                log(f"matchmaking error: {e}")

    # ---------- games ----------
    def play_game(self, gid):
        color, opp, opp_rating, sent_ply, finished = None, "?", None, -1, False
        vetoes, book_moves, last_opening = 0, 0, None
        failures = 0
        initial_ms = previous = None
        log(f"[{gid}] game started")
        try:
            while not finished and failures < 30:
                try:
                    for ev in self.api.stream(f"/api/bot/game/stream/{gid}"):
                        failures = 0
                        t = ev.get("type")
                        if t == "gameFull":
                            initial_ms = (ev.get("clock") or {}).get("initial") or initial_ms
                            white, black = ev.get("white", {}), ev.get("black", {})
                            color = chess.WHITE if white.get("id") == self.me else chess.BLACK
                            other = black if color == chess.WHITE else white
                            opp = other.get("name") or f"AI level {other.get('aiLevel')}"
                            opp_rating = other.get("rating")
                            fen = ev.get("initialFen", "startpos")
                            if fen not in ("startpos", STANDARD_FEN):
                                log(f"[{gid}] non-standard start position, resigning")
                                self.api._req("POST", f"/api/bot/game/{gid}/resign")
                                return
                            state = ev["state"]
                        elif t == "gameState" and color is not None:
                            state = ev
                        else:
                            continue
                        if state["status"] not in ("created", "started"):
                            self.finish(gid, state, color, opp, opp_rating, vetoes,
                                        last_opening, book_moves)
                            finished = True
                            break
                        moves = state["moves"].split()
                        board = chess.Board()
                        for m in moves:
                            board.push_uci(m)
                        if board.turn == color and len(moves) != sent_ply and not board.is_game_over():
                            t0 = time.monotonic()
                            mine = "w" if color == chess.WHITE else "b"
                            clock = state.get(f"{mine}time")
                            initial_ms = initial_ms or clock
                            threshold = self.session.config.resign_threshold_cp
                            if threshold is not None and self.guard:
                                with self.guard.lock:
                                    score = self.guard.score(board, color, self.cfg["quality_filter"]["depth"])
                                if score <= threshold:
                                    self.api._req("POST", f"/api/bot/game/{gid}/resign")
                                    continue
                            trace = Decision()
                            move, note, opening, top_prob = self.pick_move(
                                gid, board, state, color, opp_rating, initial_ms=initial_ms, trace=trace)
                            timing = TimingConfig.load(self.cfg.get("timing", {}))
                            forced = opening is not None or is_forced(board, move, top_prob, timing)
                            previous = sample_think_time(
                                timing, trace.elo, trace.complexity, forced=forced, clock_ms=clock,
                                initial_ms=initial_ms, increment_ms=state.get(f"{mine}inc") or 0,
                                time_factor=self.session.time_factor, previous=previous)
                            if trace.memory and timing.enabled:
                                previous += trace.memory.bump
                            if not wait_for_move(previous - (time.monotonic()-t0), self.cancel, timing.slice_sec):
                                return
                            if note and "vetoed" in note:
                                vetoes += 1
                            if opening:
                                book_moves += 1
                                last_opening = opening
                            if self.api.move(gid, move.uci()):
                                sent_ply = len(moves)
                                log(f"[{gid}] {board.fullmove_number}{'.' if color else '...'}"
                                    f"{board.san(move)} ({time.monotonic() - t0:.2f}s)"
                                    + (f"  GUARD: {note}" if note else "")
                                    + (f"  [book: {opening}]" if opening else ""))
                except Exception as e:
                    failures += 1
                    log(f"[{gid}] stream error: {e}")
                if not finished:
                    failures += 1
                    time.sleep(min(10, 1 + failures))
        finally:
            with self.lock:
                self.active.discard(gid)
                self.lines.pop((gid, color), None)
                self.last_decision.pop((gid, color), None)
                self.quality.pop((gid, color), None)
                if finished:
                    self.session.finish(time.monotonic(), self.session_rng)
                    self.session_changed.set()
                    if self.session.completed >= self.session.limit:
                        self.accepting = False
            self.book.end(gid)
            log(f"[{gid}] game thread ended")

    def pick_move(self, gid, board, state, color, opp_rating, *, initial_ms=None, trace: Decision | None = None):
        """Return (move, guard note or None, opening name if from the book, Maia's top probability)."""
        trace = trace or Decision()
        if self.style_memory:
            key = (gid, color)
            # Stream reconnects can resend the same full position after a failed POST.
            cached = self.last_decision.get(key)
            if cached and cached[0] == board.fen():
                vars(trace).update(cached[1])
                return cached[2]
            if key not in self.lines:
                self.lines[key] = LineMemory(config=MemoryConfig(**self.cfg["memory"]), rng=self.session_rng)
            trace.memory = self.lines[key].prepare(board, self.style_memory, material_cp(board))
            # Maia's WDL proxy can saturate. Use an actual root score for a possible draw.
            if self.guard and board.halfmove_clock >= DRAW_CANDIDATE_PLY and board.can_claim_threefold_repetition():
                with self.guard.lock:
                    trace.memory.eval_cp = self.guard.score(
                        board, color, self.cfg.get("quality_filter", {}).get("depth", QualityConfig.depth))
                trace.memory.evaluated = True
        result = self._select(gid, board, color, opp_rating, state, initial_ms, trace)
        if trace.memory:
            trace.record = trace.memory.commit(result[0])
            self.last_decision[key] = (board.fen(), vars(trace).copy(), result)
        return result

    def _select(self, gid, board, color, opp_rating, state, initial_ms, trace):
        timing = TimingConfig.load(self.cfg.get("timing", {}))
        clock = state.get("wtime" if color == chess.WHITE else "btime")
        penalty = timing.trouble_elo if timing.pressure(clock, initial_ms) < 1 else 0
        trace.elo = max(600, int(self.cfg["maia"]["elo"]) + self.session.elo_offset - penalty)
        move, opening = self.book.pick(gid, board, color, self.cfg)
        if move:
            return move, None, opening, 1.0
        mcfg, gcfg, scfg = self.cfg["maia"], self.cfg.get("guard", {}), self.cfg.get("style", {})
        mcfg = dict(mcfg, elo=trace.elo, timing_budget=timing, memory=trace.memory)
        if trace.memory:
            trace.memory.elo = trace.elo
        policy = None
        if "blunder" in self.cfg and self.guard:
            schedule = BlunderConfig(trace.elo, **self.cfg["blunder"])
            full_policy = []
            policy = self.maia.choose(board, dict(mcfg, raw_policy=full_policy), opp_rating,
                                      candidates=int(scfg.get("candidates", 8)))
            _, shortlist, _ = policy
            raw = full_policy or shortlist

            def evaluate(candidate: chess.Move) -> int:
                return self.guard.candidate_cp(board, candidate, schedule.nodes)

            error = maybe_blunder(board, raw, schedule, rng=self.blunder_rng, evaluate=evaluate)
            if error is not None:
                best = max(raw, key=lambda c: c["policy"])
                chosen = next(c for c in raw if c["move"] == error)
                trace.blunder_fired = True
                trace.policy_loss_cp = best["eval_cp"] - chosen["eval_cp"]
                trace.complexity = shortlist[0].get("complexity", 0.)
                trace.natural, trace.candidates = best["move"], raw
                if trace.memory:
                    trace.memory.eval_cp = best["eval_cp"]
                # Bypass style, search, guard and all corrections. pick_move records it once.
                return error, None, None, best["policy"]
        move, top = None, []
        srch = self.cfg.get("search", {})
        calc_note = None
        if srch.get("enabled") and (clock is None or clock > srch.get("min_clock_seconds", 30) * 1000):
            move, top, calc_note = self.search.choose(board, mcfg, srch, opp_rating)
        if move is None and scfg.get("enabled"):
            move, top, _ = self.maia.choose_styled(board, mcfg, scfg, opp_rating, policy=policy)
        if move is None:
            move, top, _ = policy or self.maia.choose(board, mcfg, opp_rating, candidates=8)
            if trace.memory and top:
                weights = [c["policy"] ** (1 / mcfg["temperature"]) *
                           math.exp(trace.memory.adjustment(c["move"])) for c in top]
                move = random.choices(top, weights)[0]["move"]
        top_prob = max((c["policy"] for c in top), default=0.5)
        trace.complexity = top[0].get("complexity", 0.) if top else 0.
        quality = QualityConfig(**self.cfg["quality_filter"]) if "quality_filter" in self.cfg else None
        fast = timing.enabled and is_forced(board, move, top_prob, timing)
        mc = self.cfg.get("mcts", {})
        if not fast and mc.get("enabled") and calc_note is None and top_prob < float(mc.get("skip_if_prob", 0.85)) and \
                (clock is None or clock > mc.get("min_clock_seconds", 45) * 1000):
            budget = float(mc.get("hard_seconds", 7) if top_prob < float(mc.get("hard_below", 0.35))
                           else mc.get("max_seconds", 3))
            if clock is not None:
                budget = min(budget, clock / 1000 * float(mc.get("max_clock_share", 0.04)))
            fixed = mcfg.get("oppo_elo", "opponent")
            opp = int(min(2600, max(600, fixed if isinstance(fixed, (int, float)) else (opp_rating or mcfg["elo"]))))
            if len(top) < 2:
                top = self.maia.choose(board, mcfg, opp_rating, candidates=8)[1]
            move, calc_note = self.mcts.think(board, move, top, mc, int(mcfg["elo"]), opp, budget)
        min_seconds = quality.min_clock_seconds if quality else gcfg.get("min_clock_seconds", 15)
        low_clock = clock is not None and clock < min_seconds * 1000
        if self.guard is None or low_clock:
            return move, calc_note, None, top_prob
        notes = [calc_note] if calc_note else []
        rcfg = self.cfg.get("tal_rules2", {})
        lapse = random.random() < float(rcfg.get("lapse_chance", 0))   # a moment of human inattention
        if rcfg.get("enabled") and not lapse and (clock is None or clock > rcfg.get("min_clock_seconds", 40) * 1000):
            width = int(rcfg.get("candidates", 10))
            # The style pass already scored these same child boards at the same Elo.
            cands = top[:width] if fast or (quality and len(top) >= width) else self.maia.choose(
                board, mcfg, opp_rating, candidates=width)[1]
            if len(cands) >= 2:
                natural = move
                move, _ = self.guard.tal_rules(board, cands, dict(rcfg, memory=trace.memory))
                if move != natural:
                    notes.append(f"tal rules: {board.san(move)} instead of {board.san(natural)}")
        bcfg = self.cfg.get("brilliant", {})
        if bcfg.get("enabled"):
            if len(top) < 2:
                top = self.maia.choose(board, mcfg, opp_rating, candidates=10)[1]
            move, n = self.guard.brilliant(board, move, top, bcfg)
            if n:
                notes.append(n)
        acfg = self.cfg.get("assist", {})
        if quality is not None:
            # Preserve the separate sacrifice preference. Neither old veto runs a second time.
            if acfg.get("enabled") and acfg.get("brilliant_chance"):
                move, n = self.guard.assist(board, move, top, dict(acfg, brilliant_only=True))
                if n:
                    notes.append(n)
            trace.natural, trace.candidates = move, top
            gate = self.quality.setdefault((gid, color), QualityState())
            move, n = gate.apply(self.guard, board, move, top, quality)
            if n:
                trace.intervention = True
                notes.append(n)
            return move, ("; ".join(notes) or None), None, top_prob
        if acfg.get("enabled"):
            if len(top) < 2:
                top = self.maia.choose(board, mcfg, opp_rating, candidates=8)[1]
            move, n = self.guard.assist(board, move, top, acfg)
            if n:
                notes.append(n)
        if gcfg.get("enabled"):
            move, n = self.guard.check(board, move, gcfg,
                                       lambda: self.maia.choose(board, mcfg, opp_rating, candidates=8)[1])
            if n:
                notes.append(n)
        return move, ("; ".join(notes) or None), None, top_prob

    def finish(self, gid, state, color, opp, opp_rating, vetoes=0, opening=None, book_moves=0):
        winner = state.get("winner")
        if winner is None:
            result = "draw" if state["status"] in ("draw", "stalemate") else state["status"]
        else:
            mine = "white" if color == chess.WHITE else "black"
            result = "win" if winner == mine else "loss"
        if self.style_memory and result in ("win", "loss", "draw"):
            with self.lock:
                self.style_memory.apply_game_result(result)
        self.results.append((gid, opp, opp_rating, result, state["status"], vetoes, opening, book_moves))
        log(f"[{gid}] finished vs {opp} ({opp_rating}): {result} ({state['status']}), "
            f"opening: {opening or '-'} ({book_moves} book moves), guard vetoes: {vetoes} "
            f"https://lichess.org/{gid}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--hours", type=float, default=5.0)
    p.add_argument("--check", action="store_true", help="check token and Maia, do not go online")
    args = p.parse_args()

    settings = Settings()
    cfg = settings.cfg
    api = Lichess(os.environ["LICHESS_TOKEN"])
    acc = api.account()
    me, games_played = acc["id"], acc.get("count", {}).get("all", 0)
    is_bot = acc.get("title") == "BOT"
    log(f"Lichess account: {acc['username']} | BOT: {is_bot} | games played: {games_played}")

    if not is_bot and not args.check:
        if games_played > 0:
            raise SystemExit("This account has already played games, so Lichess will not make it "
                             "a BOT account. Create a fresh account and a new token.")
        ok, msg = api.upgrade_to_bot()
        log(f"Upgrade to BOT account: {'done' if ok else 'FAILED ' + msg}")
        if not ok:
            raise SystemExit(1)

    maia = Maia(cfg["maia"]["model"], cfg["maia"].get("checkpoint"))
    guard = Guard()
    try:
        run(settings, api, maia, guard, acc, me, args)
    finally:
        guard.close()


def run(settings, api, maia, guard, acc, me, args):
    cfg = settings.cfg
    mv, _, secs = maia.choose(chess.Board(), cfg["maia"])
    log(f"Maia-3 ready ({cfg['maia']['model']}, elo {cfg['maia']['elo']}, "
        f"temp {cfg['maia']['temperature']}, top_p {cfg['maia']['top_p']}): "
        f"first move {mv} in {secs:.2f}s")
    if args.check:
        log("Check finished. Everything works; the bot did not go online.")
        return

    log(f"Blunder guard: {'ON' if cfg.get('quality_filter', cfg.get('guard', {})).get('enabled') else 'OFF'}")
    st = cfg.get("style", {})
    log(f"Style: {st.get('name', 'positional') + ' ' + str(st.get('strength')) if st.get('enabled') else 'OFF'}")
    book = Book(cfg.get("openings", {}).get("book", {}).get("path", "book.json"))
    log(f"Profile: {settings.path} | model: {cfg['maia'].get('checkpoint') or cfg['maia']['model']}")
    log(f"Opening book: {book.loaded()} positions in {len(book.openings)} openings")
    bot = Bot(settings, api, maia, guard, me, book)
    settings.start(log)
    threading.Thread(target=bot.event_loop, daemon=True).start()
    threading.Thread(target=bot.matchmaking_loop, daemon=True).start()
    perfs = acc.get("perfs", {})
    log("Lichess ratings at start: " + ", ".join(
        f"{k} {v.get('rating')} ({v.get('games')} games{', provisional' if v.get('prov') else ''})"
        for k, v in perfs.items() if k in ("bullet", "blitz", "rapid", "classical")))
    hours = min(args.hours, 5.6)
    end = time.time() + hours * 3600
    stop_accept = end - settings.cfg["session"]["stop_accepting_minutes_before_end"] * 60
    log(f"Online as https://lichess.org/@/{acc['username']} for {hours:g} h. Waiting for challenges...")

    while True:
        time.sleep(5)
        now = time.time()
        if bot.accepting and now > stop_accept:
            bot.accepting = False
            log("Session ending soon: no longer accepting challenges.")
        with bot.lock:
            busy = bool(bot.active)
        if (not bot.accepting and not busy) or now > end - 60:
            break

    bot.cancel.set()
    bot.session_changed.set()
    w = sum(r[3] == "win" for r in bot.results)
    d = sum(r[3] == "draw" for r in bot.results)
    l = sum(r[3] == "loss" for r in bot.results)
    log(f"Session over. Games: {len(bot.results)} | W {w} D {d} L {l}")
    try:
        p2 = api.account().get("perfs", {})
        rating_line = ", ".join(f"{k} {v.get('rating')} ({v.get('games')} games{', provisional' if v.get('prov') else ''})"
                                for k, v in p2.items() if k in ("blitz", "rapid"))
        log("Lichess ratings now: " + rating_line)
    except Exception:
        rating_line = "?"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(f"## Bot session\nGames: {len(bot.results)} | W {w} D {d} L {l}\n\nLichess ratings now: {rating_line}\n\n")
            for gid, opp, rating, result, status, vetoes, opening, bm in bot.results:
                f.write(f"- [{result}] vs {opp} ({rating}), {status}, {opening or 'no book'} "
                        f"({bm} book moves), guard vetoes {vetoes}: https://lichess.org/{gid}\n")


if __name__ == "__main__":
    main()
