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
    preflight = Request(base + "/move", method="OPTIONS", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-move-key"})
    with urlopen(preflight, timeout=10) as r:
        assert r.headers["Access-Control-Allow-Origin"] in ("*", origin)
        assert "x-move-key" in r.headers["Access-Control-Allow-Headers"].lower()
    for profile, target, model in [("tal", 2720, "tal.half.pt"), ("hiraku", 3200, "hikaru.half.pt")]:
        body = dict(personality=profile, target_elo=target,
                    fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        req = Request(base + "/move", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json", "Origin": origin})
        req.add_unredirected_header("X-Move-Key", os.environ["MOVE_KEY"])
        with urlopen(req, timeout=30) as r:
            d = json.load(r)
        assert d["revision"] == health["revision"] and d["personality"] == profile
        assert d["src"] == "maia" and d["model"] == model and d["style_version"] == "tuned-v1"
        assert d["uci"] in (["b1a3", "b1c3", "g1f3", "g1h3"] +
                            [f+"2"+f+n for f in "abcdefgh" for n in "34"])
        print(profile, model, d["uci"], d["think_ms"], d["timing"])


if __name__ == "__main__":
    check()
