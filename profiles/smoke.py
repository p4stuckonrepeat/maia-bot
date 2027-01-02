"""Authenticated post-deploy check. No real-game data or secrets in logs."""
import json
import os
import re
from statistics import median
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "https://maia-bot.fly.dev"
ORIGIN = "https://www.chess.com"
FEN = "r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 8"
HISTORY = {
    "root_fen": "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
    "moves": ["f8c5", "e1g1", "g8f6", "d2d3", "e8g8", "b1c3", "d7d6"],
}
LEGAL = set("a1b1 a2a3 a2a4 b2b3 b2b4 c1d2 c1e3 c1f4 c1g5 c1h6 c3a4 c3b1 c3b5 c3d5 c3e2 c4a6 c4b3 c4b5 c4d5 c4e6 c4f7 d1d2 d1e1 d1e2 d3d4 f1e1 f3d2 f3d4 f3e1 f3e5 f3g5 f3h4 g1h1 g2g3 g2g4 h2h3 h2h4".split())


def request(path, data=None, key=None, **kw):
    headers = {"Origin": ORIGIN}
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    req = Request(BASE + path, data=data, headers=headers, **kw)
    if key is not None:
        req.add_unredirected_header("X-Move-Key", key)
    return urlopen(req, timeout=90)


def check():
    for _ in range(12):
        try:
            with request("/health") as r:
                health = json.load(r)
            if (health.get("revision") == os.environ["GITHUB_SHA"] and health.get("ok")
                    and health.get("selector") == "chessds-dsc-v1"
                    and health.get("chrome_style_revision") == 2
                    and health.get("tal_revision") == 64
                    and health.get("bullet_revision") == 64 and health.get("bullet_toby_ready") and health.get("bullet_history_max_plies") == 600
                    and health.get("preset_adapter") == "toby-style-1"
                    and health.get("practice_controls_version") == 1
                    and health.get("personality_style") == "dsc-phase-v2"
                    and health.get("personality_prior_enabled") is False
                    and health.get("uses_stockfish") is False and health.get("session_cp_enabled") is False
                    and health.get("search_calls") == 0 and health.get("history_max_plies") == 7
                    and set(health.get("verified_profiles", [])) == {"tal", "hiraku"}):
                break
        except OSError:
            pass
        time.sleep(3)
    else:
        raise RuntimeError("ChessDS revision unavailable")
    print("verified ChessDS revision", health["revision"], "startup_ms", health.get("startup_ms"))
    preflight = Request(BASE+"/move", method="OPTIONS", headers={
        "Origin": ORIGIN, "Access-Control-Request-Method":"POST",
        "Access-Control-Request-Headers":"content-type,x-move-key"})
    with urlopen(preflight, timeout=10) as r:
        assert r.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert "x-move-key" in r.headers["Access-Control-Allow-Headers"].lower()
    legacy = dict(fen=FEN, pipeline_version="multipv_reweight", style_version="tuned-v1", side="w")
    try:
        with request("/move", legacy|{"personality":"tal","target_elo":2720}):
            raise RuntimeError("Unauthenticated move was accepted")
    except HTTPError as exc:
        if exc.code != 401:
            raise RuntimeError("Unexpected unauthenticated status") from None
    for profile,target,control in (("tal",2720,"rapid"),("hiraku",3200,"bullet")):
        body = legacy|{"personality":profile,"target_elo":target, "time_control":control,
                       "mode":"raw" if control=="bullet" else "signature"}
        player = {"hiraku": "hikaru", "tal": "tal"}[profile]
        assert health["preset_players"][profile] == player
        base = 60 if player == "hikaru" else 600
        with request("/players/api/bot", {"bot":player, "moves":["e2e4"], "base":base, "clock":base}, key=os.environ["MOVE_KEY"]) as r:
            game = json.load(r)
            assert game["turn"] == "w" and len(game["san"]) == 2
            assert 0 < game["think"] <= base / 30
        start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        last = None
        for _ in range(3):
            recent = {"now": last} if last else {}
            with request("/move", body | dict(fen=start, instant_book=True, opening_recent=recent),
                         key=os.environ["MOVE_KEY"]) as r:
                draw = json.load(r)
            assert draw["book_count"] and draw["revision"] == health["revision"]
            assert re.fullmatch(r"([a-h])2\1[34]|[bg]1[acfh]3", draw["uci"])
            last = draw["uci"]
        print("verified supported opening draws", player)
        # Exact Chrome opt-in preserves legitimate root support and old
        # historic book-count metadata. Scope: synthetic computer practice.
        previous = None
        allowed = ({"e2e4","d2d4","c2c4","g1f3","g2g3"} if profile == "tal" else
                   {"e2e4","d2d4","c2c4","g1f3","b2b3","d2d3","e2e3"})
        for _ in range(3):
            with request("/move", body | dict(fen=start, side="w", instant_book=True,
                         observed_positions=[], extension_policy="chrome-ideas-1",
                         initial_clock_ms=base*1000,
                         opening_recent={"now": previous} if previous else {}),
                         key=os.environ["MOVE_KEY"]) as r:
                assert r.headers.get("X-Chrome-Style") == "2"
                opening_draw = json.load(r)
            assert opening_draw["revision"] == health["revision"]
            assert opening_draw["book_count"] == (942 if profile == "hiraku" else 228)
            assert not opening_draw["toby_used"] and opening_draw["uci"] in allowed
            previous = opening_draw["uci"]
        print("verified Chrome expanded repertoire", player)
        opening = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        # Skip the position after 1.e4, as happens during a fast premove.
        game = ["e2e4", "c7c5", "g1f3", "d7d6"]
        snapshots = [start]
        for n in (2, 3, 4):
            with request("/players/api/pos", {"moves": game[:n]}, key=os.environ["MOVE_KEY"]) as r:
                snapshots.append(json.load(r)["fen"])
        for path, end, extra in (("/move", 3, {}), ("/premoves", 2, {"plan_version":5})):
            payload = body | dict(fen=snapshots[end], side="w", instant_book=True,
                                  observed_positions=snapshots[:end]) | extra
            with request(path, payload, key=os.environ["MOVE_KEY"]) as r:
                result = json.load(r)
            assert result["history_plies"] == end+1 and not result["history_reset"]
            print("verified restored history", player, path, result["history_plies"])
        # A missed or misread animation must not poison subsequent turns.
        for path, board_fen, bad, extra in (
            ("/premoves", opening, ["d2d4"], {"plan_version":5}),
            ("/move", start, ["a1a8"], {})):
            payload = body | dict(fen=board_fen, side="w", instant_book=True,
                                  history=dict(root_fen=start, moves=bad)) | extra
            with request(path, payload, key=os.environ["MOVE_KEY"]) as r:
                recovered = json.load(r)
            assert recovered["history_reset"] and recovered["history_plies"] == 0
            assert recovered["player"] == player and recovered["revision"] == health["revision"]
            print("verified availability", player, path, "recovered stale history")
        for fen,kind in ((opening,"white"), ("7k/8/8/P7/8/8/8/4K3 b - - 0 42","red")):
            with request("/premoves", body | dict(fen=fen, side="w", plan_version=5),
                         key=os.environ["MOVE_KEY"]) as r:
                v5 = json.load(r)
            frames = v5["frames"]
            assert v5["revision"] == health["revision"] and v5["player"] == player
            assert frames[0]["kind"] == kind and frames[0]["move"] == frames[1]["move"]
            if kind == "white":
                assert frames[0]["trigger"] == "c7c5"
            else:
                assert [f["move"] for f in frames[::2]] == ["a5a6", "a6a7", "a7a8q"]
            print("verified server plan", player, kind, frames[0]["move"], len(frames)//2)
        # Chrome Play Bots automatic ending previews are conditioned on one
        # projected reply and sampled from the same existing profile policy.
        ending = "7k/8/8/P7/8/8/8/4K3 b - - 0 42"
        with request("/premoves", body | dict(fen=ending, side="w", plan_version=5,
                     instant_book=True, observed_positions=[], extension_policy="chrome-ideas-1",
                     clock_ms=2500, speculative_endgames=True), key=os.environ["MOVE_KEY"]) as r:
            predicted = json.load(r)
        assert predicted["revision"] == health["revision"] and predicted["player"] == player
        hint, playable = predicted["frames"]
        assert (hint["kind"], playable["kind"]) == ("white", "play")
        assert hint["move"] == playable["move"] and hint["positions"] == [ending]
        assert re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", hint["trigger"])
        assert playable["positions"]
        print("verified Chrome model-backed endgame preview", player)
        with request("/premoves", body | dict(fen=opening, side="w", plan_version=4),
                     key=os.environ["MOVE_KEY"]) as r:
            plan = json.load(r)
        assert plan["revision"] == health["revision"] and plan["plan_version"] == 4
        assert plan["player"] == player and plan["fen"] == opening
        if plan["lines"]:
            branch, = plan["lines"]
            assert branch["trigger"] == "c7c5" and branch["reason"] == "opening"
            with request("/players/api/pos", {"moves":["e2e4", "c7c5"]}, key=os.environ["MOVE_KEY"]) as r:
                position = json.load(r)
            assert branch["fen"] == position["fen"] and branch["reply"] in position["legal"]
            print("verified exact v4 plan", player, branch["trigger"], branch["reply"])
        # ...a5 prevents White's a5, so this must never be shown in red.
        with request("/premoves", body | dict(fen="2k5/p1n5/2K5/8/P7/8/8/8 b - - 4 49",
                     side="w", plan_version=5, instant_book=True, clock_ms=2500,
                     speculative_endgames=True), key=os.environ["MOVE_KEY"]) as r:
            preview = json.load(r)
        hint, playable = preview["frames"]
        assert hint["kind"] == "amber" and hint["move"] == playable["move"] == "a4a5"
        assert (hint["covered"], hint["total"]) == (9,10) and not hint["recapture"]
        assert all("/p7/P7/" not in fen for fen in playable["positions"])
        print("verified speculative endgame", player, hint["move"], hint["covered"], hint["total"])
        # Exercise the same ahead-of-turn handshake as the extension.
        with request("/move", body | dict(fen="7k/8/8/8/8/8/P7/7K w - - 0 42",
                     side="w", instant_book=True, plan_ahead=True, preview_clock_ms=2500),
                     key=os.environ["MOVE_KEY"]) as r:
            live = json.load(r)
        successor = live["ahead"]["positions"][0]
        with request("/premoves", body | dict(fen=successor, side="w", plan_version=5,
                     instant_book=True, clock_ms=2500,
                     observed_positions=["7k/8/8/8/8/8/P7/7K w - - 0 42"]),
                     key=os.environ["MOVE_KEY"]) as r:
            early = json.load(r)
        assert early["history_plies"] == 1 and early["frames"][0]["kind"] == "red"
        assert successor in early["frames"][0]["positions"]
        if live["ahead"]["frames"]:
            assert live["ahead"]["frames"][0]["move"] == early["frames"][0]["move"]
        print("verified endgame prefetch", player, live["uci"], len(early["frames"])//2)
        if control == "bullet":
            with request("/players/api/pos", {"moves": ["e2e4"], "premoveFor": "hikaru"},
                         key=os.environ["MOVE_KEY"]) as r:
                targets = json.load(r)["premoves"]
                assert targets["e4d5"] == ["d7d5"] and "g1g3" not in targets
            with request("/premoves", body | {"fen": opening, "side": "w"}, key=os.environ["MOVE_KEY"]) as r:
                plan = json.load(r)
                assert plan["revision"] == health["revision"] and plan["fen"] == opening
                assert plan["player"] == "hikaru" and not plan["lines"]
            captures = "e2e4 c7c5 g1f3 d7d6 d2d4".split()
            with request("/players/api/pos", {"moves":captures}, key=os.environ["MOVE_KEY"]) as r:
                position = json.load(r)
            payload = body | dict(fen=position["fen"],side="w",history=dict(root_fen=start,moves=captures))
            with request("/premoves", payload, key=os.environ["MOVE_KEY"]) as r:
                data = json.load(r)
            assert data['plan_version'] == 3
            # Speculation is optional when busy. Validate any returned branch.
            for line in data["lines"]:
                assert line["trigger"] == "c5d4" and line["reply"] == "f3d4"
                with request("/players/api/pos", {"moves":captures+["c5d4"]}, key=os.environ["MOVE_KEY"]) as r:
                    after = json.load(r)
                assert line["fen"] == after["fen"] and line["reply"] in after["legal"]
            print("verified exact Bullet preparation", len(data["lines"]))
        for payload in (body | {"instant_book": True, "fen": start},
                        body | {"instant_book": True}, body | {"pipeline_version": "maia_sample_vet"},
                        body | {"fen": FEN[:-1]+"7", "history": HISTORY}):
            with request("/move", payload, key=os.environ["MOVE_KEY"]) as r:
                reply = json.load(r)
                assert r.headers["X-Pipeline"] == "alter-ego-v1"
            assert reply["revision"] == health["revision"] and reply["personality"] == profile
            assert reply["src"] in {"gaby", "toby"} and reply["model"] == "toby-2.1"
            assert reply["style_version"] == "tuned-v1" and reply["selector"] == "alter-ego-v1"
            assert reply["time_control"] == control and reply["think_time_ms"] >= 0
            if control == "bullet":
                assert reply["think_time_ms"] == 0
                assert reply["bullet_revision"] == 64
            assert reply["uses_stockfish"] is False and reply["search_calls"] == 0
            assert reply["player"] == player and reply["backend_model"] == "toby-2.1"
            assert reply["policy_family"] == "alter-ego-prime"
            assert (reply["year"], reply["rating"]) == ((1958,2695) if player=="tal" else (2015,2799))
            assert reply["history_plies"] == (7 if "history" in payload else 0)
            if payload["fen"] == start:
                assert reply["book_count"] == (942 if control == "bullet" else 228) and not reply["toby_used"]
                assert re.fullmatch(r"([a-h])2\1[34]|[bg]1[acfh]3", reply["uci"])
            else:
                assert reply["uci"] in LEGAL
            print(player, "response_ms", reply["response_ms"])

        outside = "rnbqkbnr/ppppp1pp/5p2/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
        with request("/move", body | {"fen": outside}, key=os.environ["MOVE_KEY"]) as r:
            reply = json.load(r)
            assert reply["toby_used"] and reply["src"] == "toby" and not reply["book_count"]
            print("verified Gaby to Toby handoff", player, reply["year"], reply["rating"])

        # Exercise the extension separately from the unchanged preset above.
        with request("/move", body | dict(fen=outside, instant_book=True, observed_positions=[],
                     extension_policy="chrome-ideas-1"), key=os.environ["MOVE_KEY"]) as r:
            assert r.headers.get("X-Chrome-Style") == "2"
            chrome = json.load(r)
        assert chrome["gameplay"] == "chrome-ideas-1" and re.fullmatch(r"[a-h][1-8][a-h][1-8]", chrome["uci"])
        assert chrome["uses_stockfish"] is False
        print("verified Chrome plan memory", player)
        # Synthetic computer-practice positions only: verify the exact
        # textbook draw traps addressed by the new endgame guards.
        fixture_clock = 3000 if control == "bullet" else 90000
        fixture_base = 60000 if control == "bullet" else 600000
        for fen, forbidden, expected in (
                ("5K2/8/4Pk2/8/8/8/8/8 w - - 0 51", set(), "e6e7"),
                ("8/7P/8/3K4/8/8/1R6/k7 w - - 0 51",
                 {"h7h8q", "h7h8b", "h7h8n", "b2b1"}, None)):
            fixture = body | dict(fen=fen, side="w", instant_book=True,
                observed_positions=[], extension_policy="chrome-ideas-1",
                clock_ms=fixture_clock, opponent_clock_ms=fixture_clock,
                initial_clock_ms=fixture_base)
            with request("/move", fixture, key=os.environ["MOVE_KEY"]) as r:
                verified = json.load(r)
            assert verified["revision"] == health["revision"]
            assert verified["gameplay"] == "chrome-ideas-1" and verified["uci"] not in forbidden
            if expected is not None:
                assert verified["uci"] == expected
        print("verified practice ending safeguards", player)
        # Both examples occur after the opening, past the style activation ply.
        fen, side = (("1r1nkn1r/4bp1p/p1p4B/1pqpPQ2/8/1B5P/PP1N2P1/R4R1K w k - 1 23", "w")
                     if player == "tal" else
                     ("r2r2k1/1pq2pb1/p4np1/2p1nb2/2P1p2p/1PN1P2P/PBQ1BPP1/R3RNK1 b - - 5 19", "b"))
        with request("/move", body | dict(fen=fen, side=side, instant_book=True,
                     observed_positions=[], extension_policy="chrome-ideas-1"),
                     key=os.environ["MOVE_KEY"]) as r:
            assert r.headers.get("X-Chrome-Style") == "2"
            sample = json.load(r)
            assert sample["player"] == player and sample["toby_used"] and not sample["book_count"]
            assert sample["revision"] == health["revision"] and not sample["uses_stockfish"]
            print("verified Chrome style 2", player, sample["uci"])
    with request("/move", legacy | dict(personality="tal", target_elo=2720, fen=outside,
                                        instant_book=True), key=os.environ["MOVE_KEY"]) as r:
        tal = json.load(r)
        assert tal["time_control"] == "rapid" and tal["gameplay"] == "tal-rapid-6"
        assert tal["revision"] == health["revision"] and tal["uses_stockfish"] is False
        print("verified Tal v64 rapid default", tal["response_ms"])

    # Verify that the installed board-only client can recover both real plies.
    bullet = legacy | dict(personality="hiraku", target_elo=3200, time_control="bullet",
                           instant_book=True)
    after = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    from http.client import HTTPSConnection
    third = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
    connection = HTTPSConnection("maia-bot.fly.dev", timeout=30)
    headers = {"Content-Type": "application/json", "Origin": ORIGIN,
               "X-Move-Key": os.environ["MOVE_KEY"]}
    try:
        for fen, count in ((start, 0), (after, 2), (third, 4)):
            connection.request("POST", "/move", json.dumps(bullet | {"fen": fen}),
                               headers)
            response = connection.getresponse()
            assert response.status == 200, response.status
            reply = json.loads(response.read())
            # Each worker holds its own legacy observations. Pin this test
            # like the isolated board test below.
            machine = response.getheader("X-Practice-Instance")
            if machine:
                assert re.fullmatch(r"[0-9a-f]{8,32}", machine)
                headers["fly-force-instance-id"] = machine
            print("verified bullet history", count, reply["history_plies"], reply["think_time_ms"])
            assert reply["history_plies"] == count and reply["think_time_ms"] == 0
    finally:
        connection.close()

    # The current extension includes its own trail, so either worker can reply.
    trail = {"root_fen": start, "moves": ["e2e4", "e7e5", "g1f3", "b8c6"]}
    with request("/move", bullet | {"fen": third, "history": trail}, key=os.environ["MOVE_KEY"]) as r:
        reply = json.load(r)
        assert reply["history_plies"] == 4 and reply["think_time_ms"] == 0

    forced = bullet | dict(fen="7k/8/6K1/8/8/8/8/7R b - - 0 42", side="b",
                           clock_ms=200, opponent_clock_ms=400)
    with request("/move", forced, key=os.environ["MOVE_KEY"]) as r:
        only = json.load(r)
    assert only["uci"] == "h8g8" and only["src"] == "forced" and not only["toby_used"]
    print("verified only legal move", only["response_ms"])
    check_bullet_contract(bullet, start, health["revision"])

    # Exercise the new contract independently of the unchanged legacy wire checks.
    for target, effective in ((3200, 1650), (1800, 1650), (1600, 1600)):
        payload = legacy | dict(personality="tal", target_elo=target,
                                account_rating=1500, strength_mode="clamped",
                                clock_ms=5000, time_control="rapid", mode="signature")
        with request("/move", payload, key=os.environ["MOVE_KEY"]) as r:
            reply = json.load(r)
        assert reply["revision"] == health["revision"]
        assert reply["effective_target"] == reply["dsc_mover_elo"] == effective
        assert reply.get("clamped_from") == (target if target != effective else None)
        assert reply["clock_multiplier"] == 4.0 and reply["game_mode"] == "normal"
        assert reply["strength_mode_applied"] == "clamped" and reply["opening_id"] == ""
        assert reply["backend_selector"] == "chessds-dsc-v1" and reply["uci"] in LEGAL
        assert reply["search_calls"] == 0 and reply["uses_stockfish"] is False
    with request("/admin/form_multiplier") as r:
        form = json.load(r)["form_multiplier"]
    with request("/admin/form_multiplier") as r:
        assert .75 <= form <= 1.35 and json.load(r)["form_multiplier"] == form
    print("verified practice controls v1: clamp, 5-second clock and persisted form")


    # Same off-book position, seed and eligible candidates. A difference in
    # these pinned fixture results verifies routing, not historical fidelity.
    style_fen = "1rbq1r2/5pkp/p1n1p1p1/1pnpP3/8/P1N2N2/1PPQBPPP/3RR1K1 w - - 3 16"
    known = {"b2b4", "d2f4", "d2e3", "h2h4", "f3d4", "e2f1", "h2h3"}
    for mode, control, seed in (("raw", "bullet", 5), ("signature", "rapid", 0)):
        common = legacy | dict(fen=style_fen, target_elo=1800, strength_mode="custom",
                               mode=mode, time_control=control, seed=seed)
        with request("/move", legacy | dict(fen=style_fen, personality="hiraku" if control=="bullet" else "tal",
                     time_control=control, target_elo=3200 if control=="bullet" else 2720),
                     key=os.environ["MOVE_KEY"]) as r:
            styled = json.load(r)
            assert styled["adapter"] == "toby-style-1" and styled["toby_used"]
            assert styled["gameplay"] == ("tal-rapid-6" if control == "rapid" else "continuation-10")
            print("verified Toby style head", styled["player"], styled["response_ms"])
        pair = []
        for profile in ("tal", "hiraku"):
            with request("/move", common | {"personality": profile},
                         key=os.environ["MOVE_KEY"]) as r:
                reply = json.load(r)
            if control == "bullet":
                assert reply["think_time_ms"] == reply["session_pause_seconds"] == 0
            style = reply["style_evidence"]
            assert reply["revision"] == health["revision"]
            assert reply["model"] == "dsc-23m" and reply["backend_selector"] == "chessds-dsc-v1"
            assert reply["uses_stockfish"] is False and reply["search_calls"] == 0
            assert reply["personality_style"] == "dsc-phase-v2"
            assert style["source"] == "features" and style["prior_status"] == "disabled"
            assert style["adjusted_candidates"] > 0
            name = "sustained_pressure" if profile == "tal" else "king_zone"
            assert name in style["selected_features"]
            assert reply["uci"] in reply["candidates"] and set(reply["candidates"]) <= known
            pair.append(reply)
        assert pair[0]["candidates"] == pair[1]["candidates"]
        assert [x["uci"] for x in pair] == ["d2f4", "d2e3" if control == "bullet" else "h2h4"]
        print("verified off-book profile differences", control)
    for profile in ("tal", "hiraku"):
        payload = legacy | dict(fen=style_fen, personality=profile, target_elo=3200,
                                strength_mode="custom", mode="raw", time_control="bullet", seed=1)
        with request("/move", payload, key=os.environ["MOVE_KEY"]) as r:
            reply = json.load(r)
        assert reply["candidates"] == ["b2b4"] and reply["uci"] == "b2b4"
        assert reply["personality_style"] is None
        assert reply["style_evidence"]["prior_status"] == "single-candidate"
    print("verified unchanged 3200 single-candidate cutoff")


def check_bullet_contract(bullet, start, revision):
    """Send userscript-format full histories and validate lines by independent replay."""
    def post(path, body):
        with request(path, body, key=os.environ["MOVE_KEY"]) as r:
            return json.load(r)

    moves = "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3 a7a6 c1g5 e7e6 f2f4 f8e7 d1f3 d8c7 e1c1 b8d7 g2g4 b7b5".split()
    positions = []
    for end in range(9, 21):
        trail = moves[:end]
        pos = post("/players/api/pos", {"moves": trail})
        payload = bullet | dict(fen=pos["fen"], side=pos["turn"],
                                history=dict(root_fen=start, moves=trail))
        positions.append((payload, pos["legal"]))
    for clock in (None, 500):
        elapsed, service = [], []
        toby_times = []
        for payload, legal in positions:
            body = payload if clock is None else payload | dict(clock_ms=clock, opponent_clock_ms=4500, initial_clock_ms=60000)
            begin = time.monotonic()
            reply = post("/move", body)
            elapsed.append(round(1000*(time.monotonic()-begin)))
            service.append(reply["response_ms"])
            if reply["toby_used"]:
                toby_times.append(reply["response_ms"])
            assert reply["revision"] == revision and reply["bullet_revision"] == 64
            assert reply["history_plies"] == len(body["history"]["moves"]) and reply["uci"] in legal
            assert reply["player"] == "hikaru" and reply["backend_selector"] == "alter-ego-v1"
            assert reply["uses_stockfish"] is False and reply["search_calls"] == 0
        print("Toby predictions used", len(toby_times), "server ms", toby_times)
        assert toby_times
        # Nearest rank p95 is the sample maximum for twelve observations.
        print("verified Bullet v64", clock, "ms remaining, 12 legal, server median/p95/max",
              median(service), max(service), max(service), "runner round trip",
              median(elapsed), max(elapsed), max(elapsed))


def check_isolated_practice():
    """Authenticated synthetic solo game; no external board or private data."""
    instance = None
    def call(path, body=None, key=None):
        nonlocal instance
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Origin": BASE}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = Request(BASE + path, data=data, headers=headers)
        if key is not None:
            req.add_unredirected_header("X-Move-Key", key)
        if instance and path in ("/practice/api/move", "/practice/api/state", "/practice/api/reset"):
            req.add_unredirected_header("fly-force-instance-id", instance)
        with urlopen(req, timeout=20) as r:
            if path == "/practice/api/start":
                instance = r.headers.get("X-Practice-Instance")
                if BASE == "https://maia-bot.fly.dev" or instance is not None:
                    assert re.fullmatch(r"[0-9a-f]{8,32}", instance or ""), "Missing or invalid practice routing hint"
            if body is None:
                assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
                page = r.read()
                assert b"Start practice" in page and b"Hikaru" in page
                return None
            return json.load(r)

    def reject(path, body, expected, key=None):
        try:
            call(path, body, key)
        except HTTPError as exc:
            assert exc.code == expected
        else:
            raise RuntimeError("Invalid isolated practice request accepted")

    call("/practice")
    reject("/practice/api/start", {}, 401)
    key = os.environ["MOVE_KEY"]
    reject("/practice/api/start", {"fen": FEN}, 422, key)
    state = call("/practice/api/start", {}, key)
    assert state["turn"] == "white" and state["revision"] == 0
    assert state["control"] == "1+0" and state["profile"] == "hiraku"
    assert state["moves"] == [] and state["white_ms"] == state["black_ms"] == 60000
    expected = {}
    for i, file in enumerate("abcdefgh"):
        expected.update({file+"1":"RNBQKBNR"[i], file+"2":"P",
                         file+"7":"p", file+"8":"rnbqkbnr"[i]})
    assert state["board"] == expected and len(state["legal_moves"]) == 20
    sid = state["session_id"]
    first = {"session_id":sid, "revision":0, "move":"e2e4"}
    reject("/practice/api/move", first | {"fen": FEN}, 422)
    reject("/practice/api/move", first | {"move": "e7e5"}, 422)
    # Play only the returned human moves, on this standard-start synthetic
    # board. Exercise multiple committed turns, not any arbitrary FEN.
    preferred = ("e2e4", "g1f3", "f1c4", "d2d3", "e1g1", "b1c3", "c1e3",
                 "a2a3", "h2h3", "d1d2", "a1e1", "f1e1", "b2b3", "c2c3")
    for turn in range(160):
        if state["result"] is not None:
            break
        legal = state["legal_moves"]
        move = next((m for m in preferred if m in legal), min(legal))
        body = {"session_id": sid, "revision": state["revision"], "move": move}
        previous = len(state["moves"])
        if turn:
            time.sleep(.4)
        # A concurrent legacy request may hold the shared model. The same
        # revision is retry-safe; do not generate or submit a different move.
        for attempt in range(3):
            try:
                next_state = call("/practice/api/move", body)
                break
            except HTTPError as exc:
                if exc.code == 409:
                    final = call("/practice/api/state", {"session_id": sid})
                    assert final["result"] and final["white_ms"] == 0
                    print("verified complete 1+0 practice game", len(final["moves"]), final["termination"])
                    return
                if exc.code != 429 or attempt == 2:
                    raise
                time.sleep(.4)
        assert next_state["revision"] == state["revision"] + 1
        assert next_state["session_id"] == sid
        assert set(next_state).isdisjoint({"fen", "candidates", "model_scores", "uci", "probabilities"})
        assert next_state["moves"][:previous] == state["moves"]
        assert len(next_state["moves"]) in (previous + 1, previous + 2)
        assert next_state["white_ms"] <= state["white_ms"] and next_state["black_ms"] <= state["black_ms"]
        if turn == 0:
            assert next_state["board"]["e4"] == "P" and len(next_state["moves"]) == 2
            reject("/practice/api/move", first, 409)
        state = next_state
        if not state["result"]:
            assert state["turn"] == "white" and len(state["moves"]) == previous + 2
    assert len(state["moves"]) >= 2 and state["result"] and not state["legal_moves"]
    print("verified complete 1+0 practice game", len(state["moves"]), state["result"], state["termination"])


if __name__=="__main__":
    check()
    check_isolated_practice()
