"""Authenticated, single-checkpoint ChessDS API for computer practice."""
import asyncio
import logging
import os
import random
import secrets
import threading
import time
from contextlib import ExitStack, asynccontextmanager, nullcontext
from dataclasses import dataclass
from math import exp, isfinite, log, sqrt

import chess
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler, http_exception_handler
from fastapi import Request as HTTPRequest
from starlette.concurrency import run_in_threadpool
from bot.blunder import BlunderConfig, maybe_blunder
from bot.memory import material_cp
from bot.timing import is_forced, sample_think_time
from . import dsc_behavior as human
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from . import dsc_budget, extension_intent
from .dsc_maia_prior import optional_maia_prior, prior_requested as wants_prior
from .dsc_middlegame import (MAX_TILT, STYLE_VERSION, TAL_MIN_PROB, StyleFeatures, move_features,
                             profile_config, style_score, tal_conditional_weight, TAL_CONDITIONAL_VERSION)
from .dsc_personality import OpeningEvidence, adapt_opening, recorded_choices
from .dsc_policy import DSCPolicy, REFERENCE_ELO
from .dsc_session import daily_form, session_effects
from .history import HISTORY_PLIES
from .players import PLAYERS, Players, preset
from .practice_http import BULLET_HISTORY_PLIES, TARGETS, PremoveRequest, Request, move_key, position, extension_position

REVISION = os.getenv("APP_REVISION", "local")
SELECTOR = "chessds-dsc-v1"
LOG = logging.getLogger("uvicorn.error")
# Preserve the old interpolation through 2600, including account-clamped ratings.
K_ANCHORS = ((1600, 400), (1800, 300), (2600, 300 - 800 * 240 / 920),
             (2720, 80), (3200, 60))
REDUCED_K = 250
MAX_LOG_GAP = log(10)


@dataclass(frozen=True)
class Sampling:
    phase: str
    k: float
    gap: float
    temperature: float
    confidence: float
    sharpness: float


def position_sampling(board, roots, scores, k, *, book=False):
    """Use policy separation as a confidence proxy. Never enlarge the K ceiling."""
    if book:
        gap, temp = sampling_controls(k)
        return Sampling("book", k, gap, temp, 1., 0.)
    pieces = board.occupied.bit_count()
    officers = (board.occupied & ~(board.pawns | board.kings)).bit_count()
    moves = [chess.Move.from_uci(u) for u in roots[:3]]
    sharp = 1. if board.is_check() else sum(
        board.is_capture(m) or board.gives_check(m) or bool(m.promotion)
        for m in moves) / len(moves)
    # A cluster of plausible alternatives lowers confidence. A forced
    # move keeps all probability even on a nearly empty board.
    rivals = sum(exp(3 * (scores[u] - scores[roots[0]])) for u in roots[1:3])
    confidence = 1 / (1 + rivals)
    if officers <= 4 or pieces <= 10:
        phase, width, heat = "endgame", 1., 1.12 + .14 * sharp
    elif board.ply() < 16 and pieces >= 24:
        phase, width, heat = "opening", .45, .68
    else:
        phase, width, heat = "middlegame", .92 + .08 * sharp, 1.
    phase_k = k * width
    gap, temp = sampling_controls(phase_k)
    complexity = 1.15 - .22 * pieces / 32 - .19 * sharp
    heat *= complexity * (1.55 - .95 * confidence)
    return Sampling(phase, phase_k, gap, min(1.7, max(.12, temp * heat)), confidence, sharp)


def mix_runner_up(pool, mixed, odds):
    """Fold a small runner-up draw into the same seeded categorical sample."""
    first, second = sorted(pool, key=mixed.get, reverse=True)[:2]
    lead = mixed[first] - mixed[second]
    if not 0 < lead < .35:
        return 0.
    # Fade out at exact ties to avoid a preference for UCI sort order.
    fraction = .055 * min(1., lead / .35) * (1 - lead / .35)
    mass = sum(odds)
    odds[:] = [w * (1 - fraction) + (mass * fraction if u == second else 0)
               for u, w in zip(pool, odds)]
    return fraction


@dataclass(frozen=True)
class SelectionEvidence:
    opening: OpeningEvidence
    style_source: str = "none"
    prior_status: str = "disabled"
    adjusted_candidates: int = 0
    selected_log_weight: float = 0.0
    selected_features: StyleFeatures | None = None
    sampling: Sampling | None = None
    runner_up_mix: float = 0.
    outcome_gate: dict | None = None
    conditional_style_prior: str | None = None

    @property
    def source(self):
        return "dsc-middlegame-overlay" if self.applied else self.opening.source

    @property
    def applied(self):
        return self.style_source in ("features", "maia", "features-plus-maia")

    def components(self, profile):
        features = self.selected_features
        if features is None:
            return None
        if profile == "tal":
            return dict(sacrifice_margin=features.tal_sacrifice_margin,
                        material_offer=features.tal_material_offer,
                        sustained_pressure=features.tal_sustained_pressure)
        return dict(king_zone=features.hikaru_king_zone, pawn_storm=features.hikaru_pawn_storm,
                    rook_activity=features.hikaru_rook_activity, bishop_activity=features.hikaru_bishop_activity)


def context(req):
    return req.time_control or ("bullet" if req.mode == "raw" else "rapid")


def base_k(target):
    """Use the legacy numeric anchors as dimensionless DSC sampling indices."""
    if target <= K_ANCHORS[0][0]:
        return K_ANCHORS[0][1]
    for (lo, lo_k), (hi, hi_k) in zip(K_ANCHORS, K_ANCHORS[1:]):
        if target <= hi:
            return lo_k + (target - lo) * (hi_k - lo_k) / (hi - lo)
    return K_ANCHORS[-1][1]


def clock_factor(clock_ms):
    if clock_ms is None or clock_ms > 60000:
        return 1.0
    if clock_ms >= 30000:
        return 1.5
    if clock_ms >= 10000:
        return 2.5
    return 4.0 if clock_ms >= 3000 else 8.0


def resolve_strength(req):
    # Older clients sent account_rating as an informational field. Do not silently clamp.
    if req.strength_mode == "clamped" and req.account_rating is not None and req.account_rating > 0:
        return min(req.target_elo, req.account_rating + 150), "clamped"
    return req.target_elo, "custom"


def sampling_controls(effective_k):
    """Map K to a natural-log probability gap, not an engine centipawn loss.

    At K=400 the minimum prior is one tenth of the favorite's. A bounded
    temperature also makes a K change meaningful if the legal pool is unchanged.
    Neither these controls nor the request's target are a measured engine Elo.
    """
    spread = effective_k / K_ANCHORS[0][1]
    return min(MAX_LOG_GAP, MAX_LOG_GAP * spread), min(1.7, max(.15, .85 * sqrt(spread)))


def optional_prior(board, profile, control, pool, prior, lock, requested=False):
    """Use a verified optional second prior without holding up a busy model worker."""
    if prior is None:
        return {}, "unavailable" if requested else "disabled"
    if lock is not None and not lock.acquire(blocking=False):
        return {}, "busy"
    try:
        output = prior.predict(board, profile=profile, time_control=control)
        values = {uci: float(output[uci]) for uci in pool}
        if not all(isfinite(value) and value <= 1e-12 for value in values.values()):
            return {}, "unavailable"
        best = max(values.values())
        if min(values.values()) == best:
            return {}, "neutral"
        return {uci: value - best for uci, value in values.items()}, "applied"
    except Exception as exc:
        # Optional adapter errors must not take down the default DSC practice
        # path. Error messages may contain external configuration; log type only.
        LOG.warning("Optional Maia personality prior unavailable (%s)", type(exc).__name__)
        return {}, "unavailable"
    finally:
        if lock is not None:
            lock.release()


def outcome_scores(policy, positions, side, control):
    """Expected game scores for the original mover at equal reference ratings."""
    from chessds_dsc import PositionInput
    results, pending = {}, {}
    for key, board in positions.items():
        outcome = board.outcome()
        if outcome is None:
            pending[key] = PositionInput(board, white_elo=REFERENCE_ELO, black_elo=REFERENCE_ELO,
                                         time_control=control, rating_system="other", venue="online")
        else:
            results[key] = .5 if outcome.winner is None else float(outcome.winner == side)
    if pending:
        batch = policy._model.predict_batch(list(pending.values()))
        for key, prediction in zip(pending, batch, strict=True):
            wdl = prediction.wdl
            score = (wdl.win if positions[key].turn == side else wdl.loss) + .5 * wdl.draw
            if not 0 <= score <= 1:
                raise ValueError("Invalid ChessDS outcome score")
            results[key] = score
    return results


def gate_bonuses(board, profile, features, details, policy, control, lock, *, style_target=None, weights=None):
    """Check positive attack bonuses only. Preserve every eligible DSC move."""
    from .dsc_middlegame import _unrecovered_material
    from .tal_style import _material

    gated = [u for u, weight in features.items() if weight > 0 and
             (profile == "hiraku" or details[u].tal_material_offer)]
    if not gated:
        return {}
    if lock is not None and not lock.acquire(blocking=False):
        for u in gated:
            features[u] = 0.
        return dict(checked=0, suppressed=len(gated), busy=True)
    try:
        # Keep the optional value pass bounded even in crowded tactical positions.
        # Compare each attack to the best eligible alternative, including quiet moves.
        side = board.turn
        positions = {}
        for u in features:
            child = board.copy(stack=7)
            child.push_uci(u)
            positions[u] = child
        acceptance = {}
        if profile == "tal":
            original = _material(board, side)
            for u in gated:
                acceptance[u] = []
                child = positions[u]
                for reply in child.generate_legal_captures():
                    after = child.copy(stack=7)
                    after.push(reply)
                    debt = _unrecovered_material(after, side, reply.to_square, original)
                    if debt < details[u].tal_material_offer:
                        continue
                    if len(positions) >= 10:
                        acceptance[u] = []
                        break
                    key = (u, reply.uci())
                    positions[key] = after
                    acceptance[u].append(key)
        scores = outcome_scores(policy, positions, side, control)
        best = max(scores[u] for u in features)
        cfg = profile_config(profile) if weights is None else weights
        # The requested fixed-mode tolerance is independent of every older
        # combination. In particular never relax a lower-strength shape.
        tolerance = (cfg.max_wdl_drop if (style_target, control) == (cfg.target, cfg.control)
                     else .06 if profile == "tal" else .010)
        rejected = 0
        for u in gated:
            value = scores[u]
            if profile == "tal":
                accepted = min((scores[key] for key in acceptance[u]), default=0.)
                value = min(value, accepted)
            if value <= .5 or best - value > tolerance:
                features[u] = 0.
                rejected += 1
        return dict(checked=len(gated), suppressed=rejected, positions=len(positions))
    except (ValueError, RuntimeError, ArithmeticError, AttributeError) as exc:
        # Keep the original legal policy if the optional value head fails.
        LOG.warning("ChessDS value check unavailable (%s)", type(exc).__name__)
        for u in gated:
            features[u] = 0.
        return dict(checked=0, suppressed=len(gated), unavailable=True)
    finally:
        if lock is not None:
            lock.release()


def choose(board, profile, log_priors, *, rng, mode, effective_k=400, opening_move=None,
           time_control=None, style_enabled=True, personality_prior=None, prior_lock=None,
           prior_requested=False, value_policy=None, calibrated=None, scores=None, memory=None, scheduled_move=None,
           style_target=None, weights=None, tal_conditional=False):
    log_priors, opening_evidence = adapt_opening(board, profile, log_priors)
    roots = sorted(log_priors, key=lambda uci: (-log_priors[uci], uci))[:6]
    best = log_priors[roots[0]]
    book = opening_move in log_priors or opening_evidence.source == "dsc-historical-opening"
    sampling = position_sampling(board, roots, log_priors, effective_k, book=book)
    if calibrated:
        phase, width, heat, second = calibrated
        sampling = Sampling(phase, width, sampling_controls(width)[0], heat,
                            sampling.confidence, sampling.sharpness)
    gap, temperature = sampling.gap, sampling.temperature
    pool = [uci for uci in roots if log_priors[uci] - best >= -gap]
    if scheduled_move is not None:
        evidence = SelectionEvidence(opening_evidence, "scheduled-error", "disabled", sampling=sampling)
        return scheduled_move, evidence, [scheduled_move.uci()]
    # A verified recorded book move may differ from DSC's favorite. Keep it in
    # the same-position shortlist without adding a second inference call.
    if opening_move in log_priors:
        evidence = SelectionEvidence(opening_evidence, "session-book", "book", sampling=sampling)
        return chess.Move.from_uci(opening_move), evidence, [opening_move, *(u for u in pool if u != opening_move)][:6]

    logits = {uci: (log_priors[uci] - best) / temperature for uci in pool}
    style_source = "none"
    prior_status = "disabled"
    gate = None
    feature_weights = {}
    feature_details = {}
    prior_weights = {}
    conditional_version = None
    if opening_evidence.source == "dsc-historical-opening":
        style_source, prior_status = "historical-opening", "book"
    elif len(pool) < 2:
        prior_status = "single-candidate"
    elif style_enabled:
        # Both wire modes use the same style strength. The prior DSC gap and
        # temperature define eligibility and are not recomputed after styling.
        feature_details = move_features(board, tuple(pool))
        control = time_control or ("bullet" if mode == "raw" else "rapid")
        features = {u: style_score(profile, feature_details[u], target=style_target,
                                   control=control, weights=weights) for u in pool}
        if profile == "tal":
            mass = sum(exp(value - best) for value in log_priors.values())
            for uci, detail in feature_details.items():
                if detail.tal_material_offer and exp(log_priors[uci] - best) < TAL_MIN_PROB * mass:
                    features[uci] = 0.
        if not all(isfinite(weight) and abs(weight) <= MAX_TILT for weight in features.values()):
            raise RuntimeError("Invalid ChessDS personality feature weights")
        if value_policy is not None:
            gate = gate_bonuses(board, profile, features, feature_details, value_policy, control, prior_lock,
                                style_target=style_target, weights=weights)
        if (tal_conditional and not (gate and (gate.get("busy") or gate.get("unavailable")))
                and profile == "tal" and style_target == 2720
                and control == "rapid" and mode == "raw" and effective_k == 400
                and not board.move_stack and board.fullmove_number >= 9
                and value_policy is not None and personality_prior is None and not prior_requested
                and calibrated is None and scores is None and memory is None):
            cfg = profile_config(profile) if weights is None else weights
            if (cfg.conditional_enabled and cfg.weights == cfg.legacy_weights
                    and cfg.offer_tilt == 0.0 and cfg.max_wdl_drop == .06):
                features = {u: tal_conditional_weight(board,u,feature_details[u],features[u],cfg)
                            for u in pool}
                conditional_version = TAL_CONDITIONAL_VERSION
        first = features[pool[0]]
        if any(features[uci] != first for uci in pool[1:]):
            feature_weights = features
            style_source = "features"
        prior_weights, prior_status = optional_prior(board, profile, control, pool, personality_prior,
                                                     prior_lock, requested=prior_requested)
        if prior_weights:
            style_source = "features-plus-maia" if feature_weights else "maia"

    adjustments = {uci: feature_weights.get(uci, 0.0) + prior_weights.get(uci, 0.0) for uci in pool}
    # Apply temperature to the joint product. Preserve the DSC clamp
    # and attenuate style where the base policy already has a clear lead.
    scale = min(1., 2 * (1 - sampling.confidence))
    mixed = {u: logits[u] + scale * adjustments[u] / temperature for u in pool}
    if memory:
        for u in pool:
            mixed[u] += memory.adjustment(chess.Move.from_uci(u)) / temperature
    peak = max(mixed[u] for u in pool)
    odds = [exp(mixed[u] - peak) for u in pool]
    mix = 0.
    if calibrated and len(pool) > 1:
        runner = sorted(pool, key=lambda u: scores.get(u, mixed[u]) if scores else mixed[u], reverse=True)[1]
        mix = second
        mass = sum(odds)
        odds = [w*(1-mix) + (mass*mix if u == runner else 0.) for u, w in zip(pool, odds)]
    elif not book and len(pool) > 1 and sampling.confidence < .75:
        mix = mix_runner_up(pool, mixed, odds)
    uci = rng.choices(pool, odds, k=1)[0]
    evidence = SelectionEvidence(opening_evidence, style_source, prior_status,
                                 sum(adjustments[move] != 0.0 for move in pool),
                                 feature_weights.get(uci, 0.0), feature_details.get(uci), sampling, mix, gate,
                                 conditional_version)
    return chess.Move.from_uci(uci), evidence, pool


def tal_conditional_request(req, *, legacy_sampling, prior_requested, active_prior):
    """Only the computer-practice legacy request actually covered by the audit."""
    return bool(legacy_sampling and req.personality == "tal" and req.target_elo == 2720
                and req.time_control == "rapid" and req.mode == "raw" and req.instant_book
                and req.pipeline_version == "multipv_reweight" and req.previous_game_result is None
                and req.strength_mode is None and req.session_id is None and req.session_game_number is None
                and req.history is None and req.clock_ms is None and req.initial_clock_ms is None
                and req.account_rating is None and not prior_requested and active_prior is None)


def create_app(policy=None, personality_prior=None, evaluator=None):
    players = None
    cp_lock = threading.Lock()
    lock = threading.Lock()
    ready = False
    startup_ms = None
    verified = set()
    active_prior = None
    prior_requested = False

    @asynccontextmanager
    async def lifespan(app):
        nonlocal players, policy, ready, startup_ms, active_prior, prior_requested
        if not os.getenv("MOVE_KEY"):
            raise RuntimeError("MOVE_KEY must be configured")
        started = time.monotonic()
        if policy is None:
            import torch
            threads = int(os.getenv("DSC_NATIVE_THREADS", "1"))
            if not 1 <= threads <= 4:
                raise RuntimeError("DSC_NATIVE_THREADS must be between 1 and 4")
            torch.set_num_threads(threads)
            policy = DSCPolicy()
        prior_requested = personality_prior is not None or wants_prior()
        active_prior = personality_prior if personality_prior is not None else optional_maia_prior()
        board = chess.Board()
        p = policy.predict(board, time_control="bullet")
        for profile in TARGETS:
            move, _, _ = choose(board, profile, p.log_priors, rng=random.Random(1), mode="raw", style_enabled=False)
            if not board.is_legal(move) or p.model_id != "dsc-23m":
                raise RuntimeError("DSC profile smoke failed")
            verified.add(profile)
        startup_ms = round((time.monotonic() - started) * 1000)
        try:
            with ExitStack() as resources:
                if os.getenv("PRACTICE_PLAYERS") == "1":
                    players = Players(resources)
                startup_ms = round((time.monotonic() - started) * 1000)
                ready = True
                yield
        finally:
            players = None
            ready = False
            verified.clear()
            active_prior = None

    service = FastAPI(title="ChessDS computer-practice API", lifespan=lifespan)
    service.add_middleware(
        CORSMiddleware, allow_origins=["https://www.chess.com", "https://chess.com"],
        allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["content-type", "x-move-key"],
        expose_headers=["X-Pipeline", "X-Compute-Ms", "Retry-After"],
    )

    # Fixed categories only. No FEN, headers, request bodies or user IDs.
    @service.exception_handler(RequestValidationError)
    async def validation_failed(request, error):
        if request.url.path in ("/move", "/premoves"):
            fields = set(PremoveRequest.model_fields)
            names = {str(loc[1]) if len(loc) > 1 and loc[1] in fields else "body"
                     for loc in (e["loc"] for e in error.errors())}
            LOG.warning("practice_reject schema_%s", "_".join(sorted(names)))
        return await request_validation_exception_handler(request, error)

    @service.exception_handler(HTTPException)
    async def practice_error(request, error):
        if error.status_code == 422 and request.url.path in ("/move", "/premoves"):
            reason = {"Malformed FEN":"fen", "Invalid board position":"position",
                      "Game over":"finished", "Expected the computer to move":"turn",
                      "Expected your side to move":"turn",
                      "Invalid position history":"history",
                      "History does not reach the requested FEN":"history_end"}.get(error.detail, "other")
            LOG.warning("practice_reject %s", reason)
        return await http_exception_handler(request, error)

    def infer(board, control, mover_elo=None):
        if not ready:
            raise HTTPException(503, "ChessDS is warming up")
        queued_at = time.monotonic()
        if not lock.acquire(timeout=.10):
            raise HTTPException(429, "ChessDS busy", headers={"Retry-After": "1"})
        try:
            started = time.monotonic()
            if mover_elo is None:
                prediction = policy.predict(board, time_control=control)
            else:
                prediction = policy.predict(board, time_control=control, mover_elo=mover_elo)
            return prediction, round((started - queued_at) * 1000), round((time.monotonic() - started) * 1000)
        except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
            LOG.exception("ChessDS inference failed")
            raise HTTPException(503, "ChessDS inference unavailable") from exc
        finally:
            lock.release()

    @service.get("/", include_in_schema=False)
    def source():
        ref = REVISION if len(REVISION) == 40 else "two-profile-calibration"
        return {
            "service": "Toby Alter Ego computer practice",
            "preset_sources": f"https://github.com/p4stuckonrepeat/maia-bot/blob/{ref}/players/ALTER-EGO.md",
            "preset_data": "Based on Gaby © Yosha Iglesias, gaby.tribychess.org, Part B CC BY-NC 4.0",
            "source": f"https://github.com/p4stuckonrepeat/maia-bot/tree/{ref}",
            "notices": f"https://github.com/p4stuckonrepeat/maia-bot/blob/{ref}/DSC-NOTICES.md",
            "model_author": "Albert W. Hamood (ChessDS)",
        }

    @service.get("/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        worker_ok = bool(players and players.toby and players.toby.available())
        healthy = ready and (players is None or worker_ok)
        if not healthy:
            response.status_code = 503
        return dict(ok=healthy, loaded=ready, preset_players=PLAYERS if players else {}, revision=REVISION, selector=SELECTOR,
                    model="dsc-23m", uses_stockfish=False, search_calls=0,
                    preset_engine="alter-ego-v1" if players else None,
                    preset_adapter="toby-style-1" if players else None,
                    history_max_plies=HISTORY_PLIES, startup_ms=startup_ms,
                    bullet_history_max_plies=BULLET_HISTORY_PLIES if players else None,
                    bullet_revision=BULLET_REVISION if players else None,
                    tal_revision=TAL_REVISION if players else None,
                    chrome_style_revision=extension_intent.STYLE_REVISION if players else None,
                    bullet_toby_ready=worker_ok,
                    practice_controls_version=1, session_cp_enabled=evaluator is not None,
                    human_behavior_version=1, human_timing_enabled=os.getenv("DSC_HUMAN_TIMING", "1") == "1",
                    verified_profiles=sorted(verified),
                    profile_basis="shared-dsc-plus-recorded-openings-and-bounded-style-features",
                    personality_style=STYLE_VERSION,
                    tal_conditional_prior_enabled=profile_config("tal").conditional_enabled,
                    tal_conditional_prior_version=TAL_CONDITIONAL_VERSION if profile_config("tal").conditional_enabled else None,
                    personality_prior_requested=prior_requested,
                    personality_prior_enabled=active_prior is not None)

    @service.post("/precompute")
    def precompute(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        response.headers["Cache-Control"] = "no-store"
        # Models are resident before readiness; avoid spinning CPU for a legacy
        # compatibility endpoint that otherwise wouldn't use the result.
        if not ready:
            raise HTTPException(503, "ChessDS is warming up")
        return dict(cached=False, selector=SELECTOR, search_calls=0, history_plies=len(board.move_stack))

    def move(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        seed = req.seed if req.seed is not None else secrets.randbits(64)
        start = time.monotonic()
        effective_target, strength_mode = resolve_strength(req)
        sitting, human_game, offset = human.behavior(req)
        if sitting is not None and human_game is None:
            raise HTTPException(429, "Session complete. Start a new sitting.",
                                headers={"Retry-After": "40"})
        # Serialize just this game, including retries, without locking other sessions.
        with human_game.lock if human_game else nullcontext():
            return select(req, response, board, seed, start, effective_target, strength_mode,
                          sitting, human_game, offset)

    def select(req, response, board, seed, start, effective_target, strength_mode,
               sitting, human_game, offset):
        pressure = human.TIMING.pressure(req.clock_ms, human_game.initial_ms if human_game else req.initial_clock_ms)
        conditioning = max(600, effective_target + offset - (human.TIMING.trouble_elo if pressure < 1 else 0))
        base = base_k(effective_target)
        tier = dsc_budget.tier_for(effective_target)
        session = None
        if req.session_id is not None and req.session_game_number is not None:
            try:
                line, style = human.memory_for(req, sitting, human_game, board)
                session = session_effects(board, req.personality, req.session_id,
                                          req.session_game_number, tier, style=style)
            except (OSError, ValueError, RuntimeError) as exc:
                LOG.exception("ChessDS practice session unavailable")
                raise HTTPException(503, "ChessDS practice session unavailable") from exc
        game_mode = session.game_mode if session is not None else "normal"
        clock = clock_factor(req.clock_ms)
        form = session.form_multiplier if session is not None else 1.0
        game_k = REDUCED_K if game_mode == "reduced" else base
        effective_k = game_k * clock * form
        legacy_sampling = (req.strength_mode is None and req.target_elo == TARGETS[req.personality]
                           and session is None and clock == 1.0)
        sampling_k = K_ANCHORS[0][1] if legacy_sampling else effective_k
        opening_move = session.opening_move if session is not None else None
        if not opening_move and req.instant_book:
            archive = recorded_choices(board, req.personality)
            if archive:
                opening_move = random.Random(seed).choices(list(archive), list(archive.values()))[0]
        # Older clients retain DSC's default rating input; updated clients opt
        # into explicit conditioning through the same custom/clamped control.
        mover_elo = effective_target if (req.strength_mode is not None or
                                         req.target_elo != TARGETS[req.personality]) else None
        if human_game is not None:
            mover_elo = min(effective_target, conditioning)
        prediction, queue_ms, dsc_ms = infer(board, context(req), mover_elo)
        inferred = time.monotonic()
        budget = session.budget if session else None
        calibrated = scores = None
        search_ms = 0
        if budget is not None and not opening_move:
            calibrated = dsc_budget.controls(board, tier, clock, form, game_mode == "reduced")
            if board.ply() >= 10 and evaluator is not None:
                if not cp_lock.acquire(blocking=False):
                    raise HTTPException(429, "Practice evaluator busy", headers={"Retry-After": "1"})
                try:
                    scores = evaluator(board)
                    if not scores or not scores.keys() <= prediction.log_priors.keys():
                        raise HTTPException(503, "Incomplete practice evaluation")
                except (TimeoutError, OSError) as exc:
                    raise HTTPException(503, "Practice evaluation unavailable") from exc
                finally:
                    cp_lock.release()
                search_ms = round((time.monotonic()-inferred)*1000)
        memory = record = None
        record_key = (req.personality, board.fen())
        if human_game:
            record = human_game.records.get(record_key)
            if record is None:
                memory = line.prepare(board, style, max(scores.values()) if scores else material_cp(board))
                memory.elo = effective_target
        bullet_schedule = context(req) == "bullet" and tier is not None and human_game is not None
        scheduled_move = None
        if bullet_schedule and record is None and scores and board.ply() >= 10 and abs(max(scores.values())) <= 800:
            cfg = human.profile_config(req.personality)
            raw = [dict(move=chess.Move.from_uci(u), policy=exp(prior), eval_cp=scores[u])
                   for u, prior in prediction.log_priors.items() if u in scores]
            scheduled_move = maybe_blunder(board, raw, BlunderConfig(effective_target, **cfg["blunder"]),
                                          rng=random.Random(seed))
        selected, evidence, candidates = choose(board, req.personality, prediction.log_priors,
                                                rng=random.Random(seed), mode=req.mode,
                                                calibrated=calibrated, scores=scores, memory=memory, scheduled_move=scheduled_move,
                                                effective_k=sampling_k, opening_move=opening_move,
                                                style_target=(effective_target if effective_target == req.target_elo else None),
                                                time_control=prediction.time_control,
                                                personality_prior=active_prior, prior_lock=lock,
                                                prior_requested=prior_requested,
                                                value_policy=policy if isinstance(policy, DSCPolicy) else None,
                                                tal_conditional=tal_conditional_request(req,
                                                    legacy_sampling=legacy_sampling,
                                                    prior_requested=prior_requested, active_prior=active_prior))
        guard_fired = False
        if human_game is not None and record is None and scheduled_move is None:
            with human.LOCK:
                selected, guard_fired = human.guard(board, selected, scores, prediction.log_priors, human_game,
                    quality=human.QualityConfig(**human.profile_config(req.personality)["quality_filter"]) if bullet_schedule else None)
            if selected.uci() not in candidates:
                candidates = [selected.uci(), *candidates[:5]]
        override, remaining = scheduled_move.uci() if scheduled_move else None, None if bullet_schedule else budget.remaining if budget else None
        if budget is not None and not bullet_schedule and not opening_move:
            override, remaining = budget.override(board, scores, prediction.log_priors)
            if override:
                selected = chess.Move.from_uci(override)
                candidates = [override, *[u for u in candidates if u != override][:5]]
        if record:
            guard_fired = record["guard_fired"]
            override = record.get("override") if budget is not None else None
            remaining = record.get("remaining") if budget is not None else None
            selected = chess.Move.from_uci(record["chosen_move"])
            if selected.uci() not in candidates:
                candidates = [selected.uci(), *candidates[:5]]
        if not board.is_legal(selected) or prediction.model_id != "dsc-23m":
            raise HTTPException(503, "ChessDS returned an invalid move")
        if memory:
            record = memory.commit(selected)
            record["override"], record["remaining"] = override, remaining
            record["guard_fired"] = guard_fired
            record["timing_bump"] = memory.bump
            human_game.records[record_key] = record
        book_hit = opening_move is not None and selected.uci() == opening_move
        ended = time.monotonic()
        elapsed = round((ended - start) * 1000)
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": SELECTOR,
                                 "X-Compute-Ms": str(elapsed)})
        reply = dict(quality_guard_fired=guard_fired, session_elo_offset=offset,
            session_games_limit=sitting.session.limit if sitting else None,
            uci=selected.uci(), personality=req.personality, model=prediction.model_id,
            src="chessds", selector="book" if book_hit else "profiles-v2", backend_selector=SELECTOR,
            style_version=req.style_version, mode=req.mode, time_control=prediction.time_control,
            blunder_budget_remaining=remaining, blunder_fired=override is not None,
            uses_stockfish=False, search_calls=int(bool(scores)),
            cp=max(scores.values()) if scores else None,
            delta_cp=max(scores.values())-scores[selected.uci()] if scores and selected.uci() in scores else None,
            timing=dict(dsc_ms=dsc_ms, search_ms=search_ms, queue_ms=queue_ms,
                        selection_ms=round((ended - inferred) * 1000)-search_ms, opening_hit=book_hit),
            think_ms=elapsed, revision=REVISION, history_plies=prediction.history_plies,
            profile_source="budget-override" if override else "dsc-session-book" if book_hit else evidence.source,
            personality_style=STYLE_VERSION if evidence.applied else None,
            style_evidence=dict(
                source=evidence.style_source,
                phase=evidence.sampling.phase, phase_k=evidence.sampling.k,
                confidence=evidence.sampling.confidence, sharpness=evidence.sampling.sharpness,
                runner_up_mix=evidence.runner_up_mix, outcome_gate=evidence.outcome_gate,
                features_evaluated=evidence.selected_features is not None,
                prior="maia" if evidence.prior_status == "applied" else
                      "features-only" if evidence.applied else "none",
                prior_status=evidence.prior_status, eligible_candidates=len(candidates),
                conditional_style_prior=evidence.conditional_style_prior,
                adjusted_candidates=evidence.adjusted_candidates,
                selected_feature_log_weight=None if override else evidence.selected_log_weight,
                selected_features=None if override else evidence.components(req.personality),
                historical_observations=evidence.opening.observations,
            ),
            candidates=candidates,
            requested_target=req.target_elo, effective_target=effective_target,
            strength_mode_applied=strength_mode, base_k=base, game_k=game_k, effective_k=effective_k,
            sampling_k=sampling_k, legacy_sampling=legacy_sampling,
            # Compatibility alias, NOT a centipawn evaluation or search cutoff.
            game_k_cp=round(game_k), game_k_unit="legacy-k-scale",
            log_probability_gap=evidence.sampling.gap,
            selection_temperature=evidence.sampling.temperature,
            dsc_mover_elo=mover_elo if mover_elo is not None else REFERENCE_ELO,
            strength_basis="dsc-rating-conditioning-plus-log-prior-proxy-not-calibrated-elo",
            game_mode=game_mode, opening_id=session.opening_id if session is not None else "",
            opening_plies=session.opening_plies if session is not None else 0,
            opening_exhausted=session.opening_exhausted if session is not None else False,
            clock_multiplier=clock, form_multiplier=form,
        )
        probabilities = [exp(v) for v in prediction.log_priors.values()]
        complexity = -sum(p*log(p) for p in probabilities)/log(max(2, len(probabilities)))
        forced = book_hit or is_forced(board, selected, max(probabilities), human.TIMING)
        bullet = context(req) == "bullet"
        target = 0.0
        fast_book = req.personality == "tal" and (book_hit or
            evidence.opening.source == "dsc-historical-opening" and selected.uci() in recorded_choices(board, "tal"))
        if not bullet and not fast_book:
            timing_key = (board.fen(), req.personality)
            with human.LOCK:
                target = human_game.times.get(timing_key) if human_game else None
                if target is None:
                    target = sample_think_time(human.TIMING, conditioning, complexity, forced=forced,
                        clock_ms=req.clock_ms, initial_ms=human_game.initial_ms if human_game else req.initial_clock_ms,
                        time_factor=sitting.session.time_factor if sitting else 1.,
                        rng=random.Random(seed))
                    if human_game:
                        target += record["timing_bump"]
                        human_game.times[timing_key] = target
        if record:
            reply["memory"] = dict(record, think_time=target)
        reply.update(think_time_ms=round(target*1000), complexity=complexity, is_forced=forced,
                     session_pause_seconds=human_game.pause if human_game and not bullet and not fast_book else 0.,
                     session_time_factor=sitting.session.time_factor if sitting else 1.)
        if effective_target != req.target_elo:
            reply["clamped_from"] = req.target_elo
        return reply

    from .players import BULLET_REVISION, TAL_REVISION, install_board
    install_board(service, lambda: players)

    @service.post("/premoves")
    async def premoves(req: PremoveRequest, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        if req.plan_version == 5:
            from .server_plans import build
            if not players or not preset(req) or not req.time_control or not req.side:
                raise HTTPException(422, "Expected player, side and time control")
            board, reset = await run_in_threadpool(extension_position, req)
            if reset:
                LOG.info("practice_recovered premoves_history")
            response.headers["Cache-Control"] = "no-store"
            frames = await run_in_threadpool(build, players, req, board)
            return dict(player=PLAYERS[req.personality], fen=req.fen, frames=frames,
                        plan_version=5, revision=REVISION, history_plies=len(board.move_stack), history_reset=reset)
        rapid = req.personality == "tal" and req.plan_version == 4 and req.time_control == "rapid"
        bullet = req.personality == "hiraku" and context(req) == "bullet"
        if not players or not preset(req) or not (rapid or bullet):
            raise HTTPException(422, "Expected Hikaru Bullet or Tal Rapid preset")
        board = position(req, bullet_history=True)
        if req.side != ("b" if board.turn else "w"):
            raise HTTPException(422, "Expected the computer to move")
        response.headers["Cache-Control"] = "no-store"
        clock = None if req.clock_ms is None else req.clock_ms / 1000
        other = None if req.opponent_clock_ms is None else req.opponent_clock_ms / 1000
        base = (req.initial_clock_ms or (600000 if rapid else 60000))/1000
        if req.plan_version == 4:
            plan = await run_in_threadpool(players.plan_reply, req.personality, board, clock, base, other, req.opening_recent)
        else:
            plan = await run_in_threadpool(players.prepare, board, clock, base, other)
        lines = [vars(plan)] if plan else []
        return dict(player=PLAYERS[req.personality], fen=req.fen, lines=lines,
                    plan_version=req.plan_version, revision=REVISION,
                    bullet_revision=BULLET_REVISION, history_plies=len(board.move_stack))

    @service.post("/move")
    async def delayed_move(req: Request, response: Response, request: HTTPRequest,
                           x_move_key: str | None = Header(None)):
        started = time.monotonic()
        # Session pause belongs before inference and is cancellable without holding model locks.
        move_key(x_move_key)
        extended = players and preset(req)
        if extended:
            board, reset = await run_in_threadpool(extension_position, req)
            if req.instant_book and req.side is not None and req.side != ("w" if board.turn else "b"):
                raise HTTPException(422, "Expected your side to move")
            if reset:
                LOG.info("practice_recovered move_history")
            # A bare Tal preset, like /players, defaults to rapid. Preserve
            # explicit controls and the existing defaults for other clients.
            control = (req.time_control or "rapid") if req.personality == "tal" else context(req)
            if os.getenv("FLY_MACHINE_ID"):
                response.headers["X-Practice-Instance"] = os.environ["FLY_MACHINE_ID"]
            if req.history is None and req.observed_positions is None and req.side == ("w" if board.turn else "b"):
                # The installed client has no game ID. Scope observations to a
                # process-local peer hash and verify every transition by replay.
                peer = request.headers.get("fly-client-ip") or (request.client.host if request.client else "")
                if peer:
                    client = hash((peer, request.headers.get("user-agent")))
                    board = players.turns.observe((client, req.personality, control, req.side), board)
            reply = await run_in_threadpool(players.reply, req, board, response, REVISION, control)
            reply["history_reset"] = reset
            if req.plan_ahead:
                from .server_plans import ahead
                try:
                    reply["ahead"] = await run_in_threadpool(ahead, players, req, board, reply["uci"])
                except Exception:
                    # Optional previews cannot suppress an already selected move.
                    LOG.exception("practice_recovered preview_unavailable")
            # The installed client plays on receipt. Include compute in the
            # target delay and leave headroom for its 45-second rapid timeout.
            reply["think_time_ms"] = min(reply["think_time_ms"], 40000)
            deadline = started + reply["think_time_ms"] / 1000
            while (remaining := deadline - time.monotonic()) > 0:
                if await request.is_disconnected():
                    raise HTTPException(499, "Request cancelled")
                await asyncio.sleep(min(.25, remaining))
            reply["response_ms"] = round((time.monotonic() - started) * 1000)
            return reply
        board = position(req)
        sitting, game, _ = human.behavior(req)
        # Play Bots can request a compact book response before neural inference.
        # Identified games still use the full selector for memory and retries.
        choices = recorded_choices(board, req.personality) if req.instant_book or game and req.personality == "tal" else {}
        if choices and req.instant_book and sitting is None:
            book_uci = random.Random(req.seed).choices(list(choices), list(choices.values()))[0]
            elapsed = round((time.monotonic() - started) * 1000)
            response.headers.update({"Cache-Control":"no-store", "X-Pipeline":SELECTOR,
                                     "X-Compute-Ms":str(elapsed)})
            return dict(uci=book_uci, candidates=list(choices), selector="book", src="book", model="book",
                        personality=req.personality, time_control=context(req), style_version=req.style_version,
                        backend_selector=SELECTOR, revision=REVISION, response_ms=elapsed, think_ms=elapsed,
                        think_time_ms=0, session_pause_seconds=0., search_calls=0, uses_stockfish=False,
                        blunder_fired=False, blunder_budget_remaining=None)
        if sitting is not None and game is None:
            raise HTTPException(429, "Session complete. Start a new sitting.",
                                headers={"Retry-After": "40"})
        apply_delays = context(req) != "bullet" and os.getenv("DSC_HUMAN_TIMING", "1") == "1"
        if game and choices and req.personality == "tal":
            # Never defer the between-game pause until the first off-book move.
            game.ready_at = 0.
            game.pause = 0.
        if game and apply_delays:
            while time.monotonic() < game.ready_at:
                if await request.is_disconnected():
                    raise HTTPException(499, "Request cancelled")
                await asyncio.sleep(min(human.TIMING.slice_sec, max(0, game.ready_at-time.monotonic())))
        decision_start = time.monotonic()
        reply = await run_in_threadpool(move, req, response, x_move_key)
        if apply_delays:
            deadline = decision_start + reply["think_time_ms"]/1000
            while time.monotonic() < deadline:
                if await request.is_disconnected():
                    raise HTTPException(499, "Request cancelled")
                await asyncio.sleep(min(human.TIMING.slice_sec, max(0, deadline-time.monotonic())))
        reply["response_ms"] = round((time.monotonic()-started)*1000)
        return reply

    @service.get("/admin/form_multiplier")
    def form_multiplier(response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            return {"form_multiplier": daily_form()}
        except (OSError, ValueError, RuntimeError) as exc:
            LOG.exception("ChessDS daily form unavailable")
            raise HTTPException(503, "ChessDS daily form unavailable") from exc

    # Standalone computer opponent: only a board created and maintained by
    # the isolated practice controller can reach this callback. Do not route
    # an externally provided FEN, /move request or userscript through it.
    from .isolated_board import PracticeBusy, PracticeUnavailable, mount_practice_board

    def isolated_practice_pick(board, rng, **timing):
        if not ready or policy is None:
            raise PracticeUnavailable()
        if players:
            try:
                return players.pick("hiraku", board, practice=True, control="bullet", rng=rng, **timing)
            except HTTPException as exc:
                if exc.status_code == 429:
                    raise PracticeBusy() from exc
                raise PracticeUnavailable() from exc
        # Never queue practice inference behind an existing shared request.
        # The controller already admits only a single practice turn globally.
        if not lock.acquire(blocking=False):
            raise PracticeBusy()
        try:
            from .isolated_hikaru import pick_hikaru
            return pick_hikaru(policy, board, rng), {}
        finally:
            lock.release()

    def isolated_prepare(board, clock, other):
        if players:
            return players.prepare(board, clock, opponent_clock=other, opponent=True)

    mount_practice_board(service, isolated_practice_pick, timed=True, prepare=isolated_prepare)
    return service


app = create_app()
