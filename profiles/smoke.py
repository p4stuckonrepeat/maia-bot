"""Authenticated post-deploy check. Never log request headers or error bodies."""
import json
import os
import time
from urllib.request import Request, urlopen

base = "https://maia-bot.fly.dev"
origin = "https://www.chess.com"


def check():
    for _ in range(12):
        try:
            with urlopen(base + "/health", timeout=10) as r:
                health = json.load(r)
            if health.get("revision") == os.environ["GITHUB_SHA"] and health["ok"]:
                break
        except OSError:
            pass
        time.sleep(3)
    else:
        raise RuntimeError("New revision unavailable")
    print("startup_ms", health.get("startup_ms"), "verified", health.get("verified_profiles"))
    preflight = Request(base + "/move", method="OPTIONS", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-move-key"})
    with urlopen(preflight, timeout=10) as r:
        assert r.headers["Access-Control-Allow-Origin"] in ("*", origin)
        assert "x-move-key" in r.headers["Access-Control-Allow-Headers"].lower()
    for profile, target, model in [("tal", 2720, "tal.half.pt"), ("hiraku", 3200, "hikaru.half.pt")]:
        for fen, legal in positions():
            start = time.monotonic()
            body = dict(personality=profile, target_elo=target, fen=fen)
            req = Request(base + "/move", data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json", "Origin": origin})
            req.add_unredirected_header("X-Move-Key", os.environ["MOVE_KEY"])
            with urlopen(req, timeout=30) as r:
                d = json.load(r)
            assert d["revision"] == health["revision"] and d["personality"] == profile
            assert d["src"] == "maia" and d["model"] == model and d["style_version"] == "tuned-v1"
            assert d["selector"] == "profiles-v2"
            assert d["uci"] in legal
            print(profile, model, d["uci"], d["think_ms"], d["timing"],
                  "roundtrip_ms", round((time.monotonic()-start)*1000))


def positions():
    # These white openings leave the same 20 legal black replies.
    prefix = "rnbqkbnr/pppppppp/8/8/"
    yield prefix + "8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", (
        ["b1a3", "b1c3", "g1f3", "g1h3"] + [f+"2"+f+n for f in "abcdefgh" for n in "34"])
    for suffix in ("4P3/8/PPPP1PPP/RNBQKBNR", "3P4/8/PPP1PPPP/RNBQKBNR",
                   "2P5/8/PP1PPPPP/RNBQKBNR", "8/5N2/PPPPPPPP/RNBQKB1R",
                   "8/7P/PPPPPPP1/RNBQKBNR"):
        yield prefix + suffix + (" b KQkq - 1 1" if "N2" in suffix else " b KQkq - 0 1"), (
            ["b8a6", "b8c6", "g8f6", "g8h6"] + [f+"7"+f+n for f in "abcdefgh" for n in "56"])


if __name__ == "__main__":
    check()
