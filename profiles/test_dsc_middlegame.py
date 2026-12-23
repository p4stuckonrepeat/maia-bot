"""Contract tests for bounded profile-specific weighting in the ChessDS sampler.

No model downloads, subprocess, outside API, or developer form state are needed.
"""
from contextlib import contextmanager
import math
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chess
from fastapi.testclient import TestClient

from . import dsc_native
from .dsc_middlegame import MAX_TILT, STYLE_VERSION, StyleFeatures, move_features
from .dsc_personality import OpeningEvidence
from .dsc_session import SessionEffects
from .history import replay_position


ROOT = chess.STARTING_FEN.rsplit(" ", 1)[0] + " 30"
LINE = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4"]
BOARD = replay_position(ROOT, LINE)
KEY = {"X-Move-Key": "local-middlegame-test-only"}
BODY = {"fen": BOARD.fen(), "history": {"root_fen": ROOT, "moves": LINE},
        "personality": "tal", "target_elo": 2720, "seed": 2027}


def ordinal_priors(board):
    return {u: -i * .04 for i, u in enumerate(sorted(m.uci() for m in board.legal_moves))}


def codes(moves):
    return tuple(m if isinstance(m, str) else m.uci() for m in moves)


class ProbeDSC:
    def __init__(self):
        self.calls = []

    def predict(self, board, *, time_control, mover_elo=2578):
        self.calls.append((board.fen(), codes(board.move_stack), time_control, mover_elo))
        return SimpleNamespace(
            log_priors=ordinal_priors(board), model_id="dsc-23m",
            history_plies=len(board.move_stack), time_control=time_control,
        )


class CaptureWeights:
    def choices(self, population, weights, k):
        self.weights = dict(zip(codes(population), weights))
        return [max(self.weights, key=self.weights.get)]


class DSCMiddlegame(unittest.TestCase):
    @contextmanager
    def server(self, **kwargs):
        probe = ProbeDSC()
        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"], "DSC_MAIA_PRIOR": "0"}), \
                patch("subprocess.Popen", side_effect=AssertionError("No subprocess needed")), \
                TestClient(dsc_native.create_app(probe, **kwargs)) as client:
            probe.calls.clear()  # Readiness is a separate forward, not request inference.
            yield client, probe

    def post(self, client, body):
        result = client.post("/move", headers=KEY, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["X-Pipeline"], "chessds-dsc-v1")
        data = result.json()
        self.assertEqual((data["src"], data["backend_selector"], data["model"]),
                         ("chessds", "chessds-dsc-v1", "dsc-23m"))
        self.assertEqual((data["mode"], data["time_control"], data["personality"]),
                         (body["mode"], body["time_control"], body["personality"]))
        self.assertEqual((data["uses_stockfish"], data["search_calls"], data["timing"]["search_ms"]),
                         (False, 0, 0))
        self.assertIsNone(data["cp"])
        self.assertIsNone(data["delta_cp"])
        self.assertEqual(data["history_plies"], len(LINE))
        self.assertIn(data["uci"], data["candidates"])
        self.assertTrue(1 <= len(data["candidates"]) <= 6)
        self.assertEqual(len(set(data["candidates"])), len(data["candidates"]))
        self.assertTrue(all(BOARD.is_legal(chess.Move.from_uci(u)) for u in data["candidates"]))
        return data

    @unittest.skipUnless(os.getenv("REAL_DSC") == "1", "Pinned model is optional in local unit tests")
    def test_real_model_default_conditional_release_scope(self):
        # This file is already copied and executed by the existing Docker
        # readiness test; no dependency or workflow changes are needed.
        from .dsc_policy import DSCPolicy
        from .dsc_middlegame import TAL_CONDITIONAL_VERSION, profile_config
        fen = "r2q2k1/1b1n1ppp/p2p1b2/1p3N2/3Br3/1B5P/PP3PP1/2RQR1K1 w - - 0 22"
        body = {"fen": fen, "personality": "tal", "target_elo": 2720,
                "time_control": "rapid", "instant_book": True, "seed": 2027}
        self.assertTrue(profile_config("tal").conditional_enabled)
        with patch.dict(os.environ, {"MOVE_KEY": KEY["X-Move-Key"], "DSC_MAIA_PRIOR": "0",
                                     "DSC_HUMAN_TIMING": "0", "DSC_CP_ENGINE": ""}), \
                TestClient(dsc_native.create_app(DSCPolicy())) as client:
            response = client.post("/move", headers=KEY, json=body)
            self.assertEqual(response.status_code, 200, response.text)
            actual = response.json()
            self.assertEqual(actual["style_evidence"]["conditional_style_prior"], TAL_CONDITIONAL_VERSION)
            self.assertEqual((actual["effective_target"], actual["sampling_k"], actual["dsc_mover_elo"]),
                             (2720, 400, 2578))
            self.assertFalse(actual["uses_stockfish"])
            self.assertTrue(chess.Board(fen).is_legal(chess.Move.from_uci(actual["uci"])))
            for other in ({"strength_mode": "custom"}, {"account_rating": 2700},
                          {"time_control": "bullet"}, {"pipeline_version": "maia_sample_vet"},
                          {"previous_game_result": "win"},
                          {"personality": "hiraku", "target_elo": 3200, "time_control": "bullet"}):
                result = client.post("/move", headers=KEY, json=body | other)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertIsNone(result.json()["style_evidence"]["conditional_style_prior"])

    def test_style_changes_odds_on_existing_k_pool_and_both_modes(self):
        logp = ordinal_priors(BOARD)
        roots = tuple(logp)[:6]
        baseline = BOARD.fen(), codes(BOARD.move_stack)

        def tie_break(board, moves):
            offered = codes(moves)
            self.assertEqual((board.fen(), codes(board.move_stack)), baseline)
            self.assertLessEqual(len(offered), 6)
            # Distinct profile choice on the same board, context, and priors.
            return {u: StyleFeatures(tal_log_weight=.8 if u == roots[1] else -.8,
                                     hiraku_log_weight=.8 if u == roots[2] else -.8)
                    for u in offered}

        def unweighted(_board, moves):
            return dict.fromkeys(codes(moves), StyleFeatures())

        for mode, control in (("raw", "bullet"), ("signature", "rapid")):
            for k, expected in ((20, roots[:3]), (400, roots)):
                for profile in ("tal", "hiraku"):
                    with self.subTest(mode=mode, k=k, profile=profile):
                        unstyled, styled = CaptureWeights(), CaptureWeights()
                        options = dict(mode=mode, time_control=control, effective_k=k)
                        with patch.object(dsc_native, "move_features", side_effect=unweighted):
                            old, _, old_pool = dsc_native.choose(BOARD, profile, logp, rng=unstyled, **options)
                        with patch.object(dsc_native, "move_features", side_effect=tie_break) as scorer:
                            new, _, pool = dsc_native.choose(BOARD, profile, logp, rng=styled, **options)
                        scorer.assert_called_once()
                        self.assertEqual(set(codes(scorer.call_args.args[1])), set(expected))
                        self.assertEqual(set(old_pool), set(pool))
                        self.assertEqual(set(pool), set(expected))
                        self.assertEqual(set(unstyled.weights), set(styled.weights))
                        self.assertEqual(old.uci(), roots[0])
                        self.assertEqual(new.uci(), roots[1 if profile == "tal" else 2])
                        self.assertNotEqual(unstyled.weights, styled.weights)
                        self.assertTrue(all(math.isfinite(x) and x > 0 for x in styled.weights.values()))
        self.assertEqual((BOARD.fen(), codes(BOARD.move_stack)), baseline)

    def test_http_preserves_k_controls_history_and_one_dsc_pass_for_both_modes(self):
        def favor(_board, moves):
            pool = sorted(codes(moves))
            return {u: StyleFeatures(tal_log_weight=.8 if u == pool[1] else 0.,
                                     hiraku_log_weight=.8 if u == pool[2] else 0.) for u in pool}

        with self.server() as (client, probe), patch.object(dsc_native, "move_features", side_effect=favor) as scoring:
            for mode, control in (("raw", "bullet"), ("signature", "rapid")):
                for profile in ("tal", "hiraku"):
                    with self.subTest(mode=mode, profile=profile):
                        before = len(probe.calls)
                        data = self.post(client, BODY | {
                            "mode": mode, "time_control": control, "personality": profile,
                            "strength_mode": "clamped", "account_rating": 1800, "clock_ms": 31_000,
                        })
                        self.assertEqual(probe.calls[before:], [(BOARD.fen(), tuple(LINE), control, 1950)])
                        self.assertEqual((data["requested_target"], data["effective_target"], data["clamped_from"]),
                                         (2720, 1950, 2720))
                        self.assertEqual((data["strength_mode_applied"], data["dsc_mover_elo"]), ("clamped", 1950))
                        self.assertEqual((data["clock_multiplier"], data["form_multiplier"]), (1.5, 1.0))
                        self.assertAlmostEqual(data["base_k"], dsc_native.base_k(1950))
                        self.assertAlmostEqual(data["game_k"], data["base_k"])
                        self.assertAlmostEqual(data["effective_k"], data["base_k"] * 1.5)
                        self.assertAlmostEqual(data["sampling_k"], data["effective_k"])
                        detail = data["style_evidence"]
                        self.assertEqual(detail["phase"], "middlegame")
                        self.assertLessEqual(detail["phase_k"], data["sampling_k"])
                        scores = ordinal_priors(BOARD)
                        schedule = dsc_native.position_sampling(BOARD, list(scores)[:6], scores, data["sampling_k"])
                        gap, temp = schedule.gap, schedule.temperature
                        self.assertAlmostEqual(data["log_probability_gap"], gap)
                        self.assertAlmostEqual(data["selection_temperature"], temp)
                        self.assertEqual(data["personality_style"], STYLE_VERSION)
                        self.assertEqual(data["style_evidence"]["source"], "features")
                        self.assertEqual(data["style_evidence"]["eligible_candidates"], len(data["candidates"]))
                        self.assertGreater(data["style_evidence"]["adjusted_candidates"], 0)
            self.assertEqual((len(probe.calls), scoring.call_count), (4, 4))

    def test_singleton_pool_and_recorded_opening_bypass_style_and_optional_prior(self):
        class ShouldNotRun:
            def predict(self, *_args, **_kwargs):
                raise AssertionError("Middlegame prior must not run here")

        priors = ordinal_priors(BOARD)
        legal = tuple(priors)
        prior = ShouldNotRun()
        with patch.object(dsc_native, "move_features", side_effect=AssertionError("Not a middlegame comparison")):
            picked, _, pool = dsc_native.choose(
                BOARD, "tal", {u: 0. if u == legal[0] else -40. for u in legal},
                rng=CaptureWeights(), mode="raw", time_control="bullet",
                effective_k=400, personality_prior=prior)
            self.assertEqual((picked.uci(), tuple(pool)), (legal[0], (legal[0],)))

            # A legal recorded session-book move is the only allowed addition
            # outside the precomputed K pool, and must stay unchanged.
            recorded = legal[-1]
            picked, _, pool = dsc_native.choose(
                BOARD, "tal", priors, rng=CaptureWeights(), mode="signature", time_control="rapid",
                effective_k=400, opening_move=recorded, personality_prior=prior)
            self.assertEqual(picked.uci(), recorded)
            self.assertEqual(tuple(pool), (recorded, *legal[:5]))

            with patch.object(dsc_native, "adapt_opening", return_value=(
                    priors, OpeningEvidence("dsc-historical-opening", 40, .5))):
                picked, evidence, pool = dsc_native.choose(
                    BOARD, "hiraku", priors, rng=CaptureWeights(), mode="signature", time_control="rapid",
                    effective_k=400, personality_prior=prior)
                self.assertEqual((picked.uci(), tuple(pool)), (legal[0], legal[:6]))
                self.assertEqual(evidence.source, "dsc-historical-opening")

        with self.server(personality_prior=prior) as (client, probe), \
                patch.object(dsc_native, "move_features", side_effect=AssertionError("Book must bypass style")), \
                patch.object(dsc_native, "session_effects", return_value=SessionEffects(
                    opening_move=recorded, opening_id="verified-fixture", opening_plies=6)):
            data = self.post(client, BODY | {
                "mode": "signature", "time_control": "rapid",
                "session_id": "00000000-0000-0000-0000-00000000001d", "session_game_number": 2,
            })
            self.assertEqual(len(probe.calls), 1)
            self.assertEqual((data["selector"], data["profile_source"], data["uci"]),
                             ("book", "dsc-session-book", recorded))
            self.assertEqual((data["opening_id"], data["opening_plies"]), ("verified-fixture", 6))
            self.assertIsNone(data["personality_style"])


    def test_optional_prior_changes_only_existing_odds_and_fails_to_features(self):
        class Prior:
            def __init__(self, broken):
                self.broken = broken
                self.calls = []

            def predict(self, board, *, profile, time_control):
                self.calls.append((board.fen(), profile, time_control))
                legal = tuple(ordinal_priors(board))
                # Tempt the sampler with an excellent outsider, and tilt the
                # existing pool nonuniformly. The eligible set may not expand.
                values = {u: -4. + i / 100 for i, u in enumerate(legal)}
                values[legal[-1]] = -.001
                if self.broken:
                    values[legal[0]] = math.nan
                return values

        def features(_board, moves):
            eligible = codes(moves)
            return {u: StyleFeatures(tal_log_weight=.5 if u == eligible[-1] else 0.)
                    for u in eligible}

        def overlap(client):
            return self.post(client, BODY | {"mode": "signature", "time_control": "rapid"})

        with patch.object(dsc_native, "move_features", side_effect=features):
            with self.server() as (client, probe):
                baseline = overlap(client)
                self.assertEqual(len(probe.calls), 1)
            for broken in (True, False):
                with self.subTest(broken=broken):
                    prior = Prior(broken)
                    with self.server(personality_prior=prior) as (client, probe):
                        result = overlap(client)
                        self.assertEqual(len(probe.calls), 1)
                    self.assertEqual(prior.calls, [(BOARD.fen(), "tal", "rapid")])
                    self.assertEqual(set(result["candidates"]), set(baseline["candidates"]))
                    self.assertNotIn(tuple(ordinal_priors(BOARD))[-1], result["candidates"])
                    self.assertEqual(result["personality_style"], STYLE_VERSION)
                    self.assertEqual(result["style_evidence"]["source"],
                                     "features" if broken else "features-plus-maia")
                    self.assertEqual(result["style_evidence"]["prior_status"],
                                     "unavailable" if broken else "applied")
                    if broken:
                        self.assertEqual(result["uci"], baseline["uci"])

    def test_real_feature_contrasts_and_color_symmetry(self):
        quiet = chess.Board("6k1/5ppp/p7/8/8/R7/2B2PPP/6K1 w - - 0 30")
        rook = chess.Board("6k1/5p1p/p7/8/6P1/8/2B2P2/R5K1 w - - 0 30")
        storm = chess.Board("6k1/5p1p/p7/8/6PP/8/2B2P2/R5K1 w - - 0 30")
        offer = chess.Board("6k1/5ppp/p7/6N1/7Q/6R1/2B2PPP/6K1 w - - 0 30")

        def mirrored(move):
            m = chess.Move.from_uci(move)
            return chess.Move(chess.square_mirror(m.from_square), chess.square_mirror(m.to_square),
                              promotion=m.promotion).uci()

        def compare(board, a, b, field):
            before = board.fen(), codes(board.move_stack)
            f = move_features(board, (a, b))
            mirror = move_features(board.mirror(), (mirrored(a), mirrored(b)))
            self.assertGreater(getattr(f[a], field), getattr(f[b], field))
            for move in (a, b):
                original = f[move]
                self.assertAlmostEqual(getattr(original, field), getattr(mirror[mirrored(move)], field))
                for weight in (original.tal_log_weight, original.hiraku_log_weight):
                    self.assertTrue(math.isfinite(weight) and abs(weight) <= MAX_TILT)
            self.assertEqual((board.fen(), codes(board.move_stack)), before)
            return f[a]

        self.assertGreater(compare(quiet, "a3g3", "a3a4", "tal_sustained_pressure").tal_log_weight, 0)
        self.assertGreater(compare(offer, "g5f7", "g5e4", "tal_sacrifice_margin").tal_material_offer, 0)
        self.assertGreater(compare(storm, "g4g5", "a1b1", "hikaru_pawn_storm").hiraku_log_weight, 0)
        self.assertGreater(compare(rook, "a1a3", "a1b1", "hikaru_rook_activity").hiraku_log_weight, 0)

    def test_true_guards_are_on_style_bonus_not_a_mate_claim(self):
        # The bishop move leaves a real off-square queen loss. Do not inflate
        # its style from increased bishop activity; the move is still legal.
        exposed = chess.Board("r1b2rk1/1pq2pp1/p2p3p/2n1p3/3NPQ2/2NB4/PPP3PP/2KRR3 w - - 0 17")
        hanging = move_features(exposed, ("d3c4",))["d3c4"]
        self.assertEqual(hanging.tal_log_weight, 0)
        self.assertLessEqual(hanging.hiraku_log_weight, 0)
        self.assertGreater(hanging.hikaru_bishop_activity, 0)

        draw = chess.Board("k7/8/1QK5/8/8/8/8/8 w - - 0 30")
        self.assertTrue(draw.is_legal(chess.Move.from_uci("b6c7")))
        child = draw.copy()
        child.push_uci("b6c7")
        self.assertTrue(child.is_stalemate())
        self.assertEqual(move_features(draw, ("b6c7",))["b6c7"], StyleFeatures())

        for malformed in (("e2e5",), ("e2e4", "e2e4"), tuple(ordinal_priors(chess.Board()))[:7]):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                move_features(chess.Board(), malformed)


class OutcomeGate(unittest.TestCase):
    def test_tal_acceptance_must_stay_positive(self):
        board = chess.Board("r2q2k1/1b1n1ppp/p2p1b2/1p3N2/3Br3/1B5P/PP3PP1/2RQR1K1 w - - 0 22")
        details = move_features(board, ("b3f7", "e1e4"))
        for accepted in (.48, .55):
            def values(policy, positions, side, control):
                self.assertIn(("b3f7", "g8f7"), positions)
                return {key: accepted if isinstance(key, tuple) else .56 for key in positions}

            weights = {"b3f7": .6, "e1e4": 0.}
            with patch.object(dsc_native, "outcome_scores", values):
                result = dsc_native.gate_bonuses(board, "tal", weights, details, object(), "bullet", None)
            self.assertEqual(result["checked"], 1)
            self.assertEqual(result["suppressed"], int(accepted <= .5))
            self.assertEqual(weights["b3f7"], .6 if accepted > .5 else 0.)

    def test_hiraku_rejects_winning_but_inferior_attack(self):
        weights = {"e2e4": .5, "d2d4": 0.}
        with patch.object(dsc_native, "outcome_scores", return_value={"e2e4": .65, "d2d4": .75}):
            result = dsc_native.gate_bonuses(chess.Board(), "hiraku", weights, {}, object(), "rapid", None)
        self.assertEqual(result["suppressed"], 1)
        self.assertEqual(weights, {"e2e4": 0., "d2d4": 0.})

    def test_hiraku_near_tie_gate(self):
        for gap, expected in ((.009, .5), (.012, 0.), (.020, 0.)):
            with self.subTest(gap=gap):
                scores = {"e2e4": .65 - gap, "d2d4": .65}
                weights = {"e2e4": .5, "d2d4": 0.}
                with patch.object(dsc_native, "outcome_scores", return_value=scores):
                    dsc_native.gate_bonuses(chess.Board(), "hiraku", weights, {}, object(), "rapid", None)
                self.assertEqual(weights["e2e4"], expected)
                self.assertEqual(weights["d2d4"], 0.)

    def test_outcome_perspective(self):
        white = chess.Board()
        black = white.copy()
        black.push_uci("e2e4")
        prediction = SimpleNamespace(wdl=SimpleNamespace(win=.7, draw=.2, loss=.1))
        policy = SimpleNamespace(_model=SimpleNamespace(predict_batch=lambda items: [prediction] * len(items)))
        values = dsc_native.outcome_scores(policy, {"a": white, "b": black}, chess.WHITE, "bullet")
        self.assertAlmostEqual(values["a"], .8)
        self.assertAlmostEqual(values["b"], .2)


class PhaseSampling(unittest.TestCase):
    def test_high_target_k(self):
        for elo in range(1800, 2601):
            self.assertAlmostEqual(dsc_native.base_k(elo), 300 - (elo - 1800)*240/920)
        self.assertEqual(dsc_native.base_k(1600), 400)
        self.assertEqual(dsc_native.base_k(2720), 80)
        self.assertEqual(dsc_native.base_k(3200), 60)
        self.assertEqual(dsc_native.REDUCED_K, 250)

    def test_confidence_and_phase(self):
        def schedule(board, step):
            roots = sorted(m.uci() for m in board.legal_moves)[:6]
            return dsc_native.position_sampling(board, roots, {u: -i*step for i,u in enumerate(roots)}, 300)

        opening = schedule(chess.Board(), .01)
        middle = schedule(chess.Board(ROOT), .01)
        end = schedule(chess.Board("8/p5r1/8/3pp3/1P1k1p1R/6Pp/P3KP2/8 b - - 0 43"), .01)
        decisive = schedule(chess.Board(ROOT), 2.)
        self.assertEqual((opening.phase, middle.phase, end.phase), ("opening", "middlegame", "endgame"))
        self.assertLess(opening.k, middle.k)
        self.assertLess(opening.temperature, middle.temperature)
        self.assertLess(middle.temperature, end.temperature)
        self.assertLess(middle.confidence, decisive.confidence)
        self.assertLess(decisive.temperature, middle.temperature)

    def test_runner_up_only_on_close_lead(self):
        for lead in (0., .18, 1.):
            odds = [1., math.exp(-lead), .1]
            before = odds.copy()
            fraction = dsc_native.mix_runner_up(["a", "b", "c"], {"a": 0., "b": -lead, "c": -2.3}, odds)
            self.assertAlmostEqual(sum(odds), sum(before))
            if lead == .18:
                self.assertTrue(0 < fraction < .06)
                self.assertGreater(odds[1], before[1])
            else:
                self.assertEqual(before, odds)

    def test_sustained_check_after_acceptance(self):
        board = chess.Board("r2q2k1/1b1n1ppp/p2p1b2/1p3N2/3Br3/1B5P/PP3PP1/2RQR1K1 w - - 0 22")
        offer = move_features(board, ["b3f7"])["b3f7"]
        self.assertEqual(offer.tal_material_offer, 2)
        self.assertGreater(offer.tal_sacrifice_margin, 0)
        self.assertGreater(offer.tal_log_weight, offer.hiraku_log_weight)


@unittest.skipUnless(os.getenv("REAL_DSC") == "1", "requires pinned DSC-23M")
class RealStyle(unittest.TestCase):
    def test_outside_book(self):
        import random
        import torch
        torch.set_num_threads(1)
        policy = dsc_native.DSCPolicy()
        middle = chess.Board("1rbq1r2/5pkp/p1n1p1p1/1pnpP3/8/P1N2N2/1PPQBPPP/3RR1K1 w - - 3 16")
        attack = replay_position("r1bq1rk1/5ppp/p2p1b2/1p2n3/3BP3/1B5P/PP3PP1/R2QRNK1 b - - 0 18",
                                 "c8b7 a1c1 e5d7 f1g3 f8e8 g3f5 e8e4".split())
        for board, target, seed in ((middle, 1800, 5), (attack, 3200, 0)):
            logits = policy.predict(board, time_control="bullet", mover_elo=target).log_priors
            results = [dsc_native.choose(board, profile, logits, rng=random.Random(seed),
                                         mode="raw", effective_k=dsc_native.base_k(target), value_policy=policy)
                       for profile in ("tal", "hiraku")]
            (tal, a, pool), (hiraku, b, other) = results
            self.assertEqual(pool, other)
            self.assertTrue(a.applied or b.applied)
            self.assertNotEqual(tal, hiraku)
            print(f"{target} Tal {tal} / Hiraku {hiraku}")


if __name__ == "__main__":
    unittest.main()
