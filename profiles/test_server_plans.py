import os
from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import patch

import chess
from fastapi import HTTPException

from .players import Players, book_key, repertoire, PLAYERS
from .practice_http import PremoveRequest, TARGETS
from .server_plans import build


def request(board, profile="tal", **options):
    return PremoveRequest(plan_version=5, personality=profile, target_elo=TARGETS[profile],
                          time_control="rapid" if profile == "tal" else "bullet", fen=board.fen(),
                          side="b" if board.turn else "w", **options)


class ServerPlans(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"TOBY_DIR": "fixture"}))
        stack.enter_context(patch("profiles.toby.Toby"))
        self.p = Players(stack)

    def test_book_conflict_and_memory(self):
        b = chess.Board()
        b.push_san("e4")
        expected = b.copy()
        expected.push_san("c5")
        for profile in ("tal", "hiraku"):
            req = request(b, profile, past_openings={book_key(expected): "g1f3"})
            with patch.object(self.p, "_distribution", wraps=self.p._distribution) as distribution:
                frames = build(self.p, req, b)
                self.assertEqual(distribution.call_args.kwargs["previous"], "g1f3")
            hint, play = frames
            self.assertEqual(hint["kind"], "white")
            self.assertEqual(hint["trigger"], "c7c5")
            self.assertEqual(hint["move"], play["move"])
            self.assertIn(expected.fen(), play["positions"])
            self.assertIn(play["move"], repertoire(self.p.profiles[PLAYERS[profile]], expected)[1])
            if profile == "tal":
                self.assertEqual(play["move"], "g1f3")
        self.p.toby.predict.assert_not_called()

    def test_race_and_continuity(self):
        b = chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        move = chess.Move.from_uci("a2a4")
        with patch.object(self.p, "_distribution", return_value=([move],[1.],0)) as model:
            frames = build(self.p, request(b), b)
        self.assertEqual(model.call_count, 1)
        self.assertEqual([f['move'] for f in frames[::2]], "a2a4 a4a5 a5a6 a6a7 a7a8q".split())
        for hint, play in zip(frames[::2], frames[1::2]):
            self.assertEqual((hint["kind"], play["kind"]), ("red", "play"))
            self.assertEqual(hint["move"], play["move"])
            for state in hint["positions"]:
                parent = chess.Board(state)
                for trigger in list(parent.legal_moves):
                    parent.push(trigger)
                    self.assertIn(parent.fen(), play["positions"])
                    self.assertTrue(parent.is_legal(chess.Move.from_uci(play["move"])))
                    parent.pop()

    def test_manual(self):
        b = chess.Board("8/8/3k4/P7/8/8/8/4K3 b - - 0 42")
        moves = "a5a6 a6a7 a7a8q".split()
        with self.assertRaises(HTTPException):
            build(self.p, request(b, plan_mode="queue", plan_moves=moves), b)
        b = chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42')
        req = request(b, plan_mode="queue", plan_moves="a2a3 a3a4 a4a5 a5a6 a6a7 a7a8n".split())
        self.assertEqual(len(build(self.p, req, b)), 12)
        b = chess.Board()
        req = request(b, plan_mode="line", plan_moves="e2e4 c7c5 g1f3".split())
        req.side = 'w'
        frames = build(self.p, req, b)
        self.assertEqual([f['kind'] for f in frames], ['play','white','play'])
        self.assertEqual(frames[1]['trigger'], 'c7c5')

    def test_live_turn_has_priority_over_speculation(self):
        board = chess.Board()
        board.push_san("e4")
        board.push_san("f6")
        self.p.live_requests = 1
        with self.assertRaises(HTTPException) as busy:
            self.p._distribution('tal', board, speculative=True)
        self.assertEqual(busy.exception.status_code, 429)
        self.p.toby.predict.assert_not_called()
        self.p.live_requests = 0
        self.p.toby.predict.return_value = None
        with self.assertRaises(HTTPException):
            self.p._distribution('tal', board)
        self.assertFalse(self.p.worker.locked())
        self.assertEqual(self.p.live_requests, 0)

    def test_history_recovery_is_scoped_and_validates_board(self):
        from .practice_http import extension_position
        board = chess.Board()
        board.push_san("e4")
        for moves in (["d2d4"], ["e2e5"]):
            req = request(board, history=dict(root_fen=chess.STARTING_FEN, moves=moves))
            with self.assertRaises(HTTPException):
                extension_position(req)
            req.instant_book = True
            recovered, reset = extension_position(req)
            self.assertTrue(reset)
            self.assertEqual(recovered.fen(), board.fen())
            self.assertFalse(recovered.move_stack)
            for fen in ("invalid", chess.Board(None).fen(), "7k/6Q1/6K1/8/8/8/8/8 b - - 0 42"):
                req.fen = fen
                with self.assertRaises(HTTPException):
                    extension_position(req)
        req = request(board, instant_book=True,
                      history=dict(root_fen=chess.STARTING_FEN, moves=["e2e4"]))
        valid, reset = extension_position(req)
        self.assertFalse(reset)
        self.assertEqual(valid.move_stack, board.move_stack)

    def test_complete_replay_survives_skipped_updates(self):
        from .practice_http import extension_position
        for line in ("e4 e5 Nf3 Nc6 Bc4 Bc5 O-O Nf6 d3 d6",
                     "e4 f6 d4 e5 dxe5 fxe5", "e4 c5 Nf3 d6 d4 cxd4",
                     "e4 a6 e5 d5 exd6 cxd6"):
            board = chess.Board()
            seen = []
            for token in line.split():
                seen.append(board.fen(en_passant="fen"))
                board.push_san(token)
            for profile in ('tal', 'hiraku'):
                for observations in (seen, seen[::2], [seen[0], "broken"] + seen[2:]):
                    req = request(board, profile, instant_book=True, observed_positions=observations)
                    restored, reset = extension_position(req)
                    self.assertFalse(reset)
                    self.assertEqual(restored.move_stack, board.move_stack)
                    self.assertEqual(restored.fen(), board.fen())

    def test_ambiguous_gap_retains_only_proven_tail(self):
        from .practice_http import extension_position
        b = chess.Board()
        seen = []
        for san in "e4 a6 e5 d5 exd6 cxd6".split():
            if san != "exd6":
                seen.append(b.fen())
            b.push_san(san)
        # ...d5 exd6 e.p. and ...d6 exd6 lead to the same position.
        result, reset = extension_position(request(b, instant_book=True, observed_positions=seen))
        self.assertFalse(reset)
        self.assertEqual(result.move_stack, b.move_stack[-1:])

    def test_history_rights_promotions_and_repetition(self):
        from .practice_http import extension_position
        b = chess.Board("7k/P7/8/8/8/8/4P3/7K w - - 0 42")
        root = b.fen()
        b.push_uci('a7a8n')
        b.push_san('Kg7')
        result, _ = extension_position(request(b, instant_book=True, observed_positions=[root]))
        self.assertEqual(result.move_stack, b.move_stack)
        b.halfmove_clock += 1
        self.assertTrue(extension_position(request(b, instant_book=True, observed_positions=[root]))[1])
        b = chess.Board()
        seen = []
        for san in "Nf3 Nf6 Ng1 Ng8".split()*4:
            seen.append(b.fen())
            b.push_san(san)
        with self.assertRaises(HTTPException):
            extension_position(request(b, instant_book=True, observed_positions=seen))

    def test_preview_draw_does_not_consume_turn_randomness(self):
        import random
        b = chess.Board()
        b.push_san("e4")
        state = random.getstate()
        build(self.p, request(b), b)
        self.assertEqual(random.getstate(), state)

    def test_endgame_proof_works_with_busy_model_for_both_sides(self):
        for profile in ('tal','hiraku'):
            for board in (chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42'),
                          chess.Board('7k/8/8/8/8/8/P7/7K b - - 0 42').mirror()):
                self.p.bullet.busy.set()
                before = board.fen()
                with patch('profiles.server_plans.time.monotonic',return_value=1):
                    frames = build(self.p, request(board, profile, clock_ms=2400), board)
                self.assertEqual(len(frames), 10)
                self.assertEqual(board.fen(), before)
                self.assertTrue(all(f['kind']=='red' for f in frames[::2]))
                self.assertTrue(frames[-1]['move'].endswith('q'))
        self.p.toby.predict.assert_not_called()

    def test_preview_matches_actual_successor_without_changing_live_state(self):
        from .server_plans import ahead
        from .practice_http import Request
        b = chess.Board('7k/8/8/8/8/8/P7/7K w - - 0 42')
        req = Request(fen=b.fen(), side='w', personality='tal', target_elo=2720,
                      time_control='rapid', instant_book=True, preview_clock_ms=2500)
        self.assertIsNone(ahead(self.p,req,b,'a2a4'))
        req.plan_ahead=True
        with patch('profiles.server_plans.time.monotonic',return_value=1):
            result=ahead(self.p,req,b,'a2a4')
        self.assertFalse(b.move_stack)
        self.assertIsNone(req.clock_ms)
        b.push_uci('a2a4')
        self.assertEqual(set(result['positions']),{b.fen(),b.fen(en_passant='fen')})
        self.assertEqual(result['frames'][0]['move'],'a4a5')
        self.assertEqual(result['frames'][0]['kind'],'red')
        self.p.toby.predict.assert_not_called()

    def test_no_partial_red_on_timeout_or_refutation(self):
        from .server_plans import red_queue
        b = chess.Board('8/8/3k4/P7/8/8/8/4K3 b - - 0 42')
        req = request(b,'hiraku',clock_ms=1000)
        self.assertEqual(red_queue({},req,b,0),[])
        frames = build(self.p,req,b)
        self.assertNotEqual([f['move'] for f in frames[::2]],['a5a6','a6a7','a7a8q'])
        frontier=[b]
        for hint in frames[::2]:
            self.assertEqual(hint['kind'],'red')
            children=[]
            for pos in frontier:
                for m in list(pos.legal_moves):
                    child=pos.copy()
                    child.push(m)
                    child.push_uci(hint['move'])
                    children.append(child)
            frontier=children

    def test_speculative_pawn_covers_exactly_nine_replies(self):
        from .server_plans import step, sound
        b = chess.Board('2k5/p1n5/2K5/8/P7/8/8/8 b - - 4 49')
        self.p.bullet.busy.set()
        for profile in ('tal', 'hiraku'):
            for board in (b, b.mirror()):
                req = request(board, profile, clock_ms=2500)
                self.assertEqual(build(self.p, req, board), [])
                req.speculative_endgames = True
                hint, play = build(self.p, req, board)
                self.assertEqual((hint['kind'], hint['covered'], hint['total']), ('amber', 9, 10))
                self.assertFalse(hint['recapture'])
                move = chess.Move.from_uci(hint['move'])
                self.assertEqual(move.uci(), 'a4a5' if board.turn == chess.BLACK else 'a5a4')
                for reply in board.legal_moves:
                    child = step(board, reply)
                    self.assertEqual(child.fen() in play['positions'], child.is_legal(move))
                    if child.is_legal(move):
                        self.assertTrue(sound(child, move, step(child, move)))
                    else:
                        self.assertEqual(reply.to_square, move.to_square)
        self.p.toby.predict.assert_not_called()

    def test_amber_never_replaces_red_or_a_manual_proof(self):
        race = chess.Board('7k/8/8/P7/8/8/8/4K3 b - - 0 42')
        req = request(race, 'hiraku', speculative_endgames=True)
        self.assertEqual([f['kind'] for f in build(self.p, req, race)[::2]], ['red']*3)
        blocked = chess.Board('2k5/p1n5/2K5/8/P7/8/8/8 b - - 4 49')
        req = request(blocked, 'hiraku', speculative_endgames=True,
                      plan_mode='queue', plan_moves=['a4a5'])
        with self.assertRaises(HTTPException):
            build(self.p, req, blocked)
        opening = chess.Board()
        opening.push_san('e4')
        req = request(opening, 'hiraku', speculative_endgames=True)
        self.assertEqual(build(self.p, req, opening)[0]['kind'], 'white')

    def test_rare_recaptures_and_guarded_promotion(self):
        from .server_plans import step, amber_step
        b = chess.Board('8/8/8/8/5Q1p/4K2k/8/8 w - - 1 64')
        req = request(b, 'hiraku', speculative_endgames=True)
        hint, play = build(self.p, req, b)
        self.assertTrue(hint['recapture'])
        self.assertEqual((hint['move'],hint['covered'],hint['total']), ('h3h4',1,29))
        self.assertEqual(play['positions'], [step(b,chess.Move.from_uci('f4h4')).fen()])
        b = chess.Board('8/1R1b3r/1p4P1/2k2p2/3N4/4P3/8/6K1 b - - 0 43')
        req = request(b, 'hiraku', speculative_endgames=True)
        self.assertIsNone(amber_step({}, req, b, 0, ()))
        with patch('profiles.server_plans.time.monotonic',return_value=1):
            frames = build(self.p, req, b)
        self.assertEqual([(h['kind'],h['move']) for h in frames[::2]],
                         [('amber','g6h7'),('red','h7h8q')])
        for pos in frames[2]['positions']:
            root = chess.Board(pos)
            for reply in root.legal_moves:
                child = step(root, reply)
                self.assertIn(child.fen(), frames[3]['positions'])
                self.assertTrue(child.is_legal(chess.Move.from_uci('h7h8q')))

    def test_amber_rejects_unsound_executions_and_keeps_rng(self):
        from .server_plans import amber_step
        import random
        b = chess.Board('2k5/p1n5/2K5/8/P7/8/8/8 b - - 4 49')
        req = request(b, 'hiraku', speculative_endgames=True)
        before = random.getstate()
        with patch('profiles.server_plans.sound', return_value=False):
            self.assertIsNone(amber_step({}, req, b, float("inf"), ()))
        self.assertEqual(random.getstate(), before)
