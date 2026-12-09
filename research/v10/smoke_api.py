"""Actual-model HTTP smoke, and refresh fast-profile evidence after latency tuning."""
import argparse
import json
from pathlib import Path
import chess
from fastapi.testclient import TestClient


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--checkpoint", type=Path, required=True)
    a.add_argument("--cache", type=Path, required=True)
    a.add_argument("--history-report", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    args = a.parse_args()
    from research.v6_independent.foundation_loader import load
    from tal.v10_policy import Tal10, PROFILES
    from tal.v10_api import create_app
    model = Tal10(load(args.checkpoint, "dsc-150m", threads=2))
    data = json.loads((args.cache/"validation.json").read_text())
    history = json.loads(args.history_report.read_text())
    for row in history["search_smoke"]:
        record = next(r for r in data if r["game"] == row["game"] and r["fen"] == row["fen"])
        b = chess.Board()
        for u in record["history"]:
            b.push_uci(u)
        u = model.select(b, "bullet")
        assert chess.Move.from_uci(u) in b.legal_moves
        row["v10"]["bullet"] = {"uci": u, "search": dict(model.last_stats)}
    history["search_smoke_note"] = "Eight fixed diagnostic positions; bullet refreshed after limiting it to one native root evaluation. Small development smoke, not an Elo or promotion benchmark."
    args.history_report.write_text(json.dumps(history, indent=2)+"\n")
    key = "local-test-key-1234567890"
    client = TestClient(create_app(model, key, cors_origins=["https://www.chess.com"]))
    headers = {"X-API-Key": key, "Origin": "https://www.chess.com"}
    r = data[0]
    payload = {"fen": chess.STARTING_FEN, "moves": r["history"], "expected_fen": r["fen"]}
    results = {}
    for mode in PROFILES:
        first = client.post("/analyze", headers=headers, json={**payload, "mode": mode})
        assert first.status_code == 200, first.text
        d = first.json()
        b = chess.Board(r["fen"])
        assert chess.Move.from_uci(d["uci"]) in b.legal_moves
        assert d["time_control"] == mode
        assert d["history_plies"] == len(r["history"])
        assert first.headers["access-control-allow-origin"] == headers["Origin"]
        again = client.post("/analyze", headers=headers, json={**payload, "mode": mode}).json()
        assert again["uci"] == d["uci"] and again["search"]["cache_hit"]
        results[mode] = {"http_status": first.status_code, "uci": d["uci"], "search": d["search"],
                         "repeat_cache_hit": again["search"]["cache_hit"]}
        print(mode, results[mode], flush=True)
    args.out.write_text(json.dumps({"api_version": client.get("/health").json()["api_version"],
                                   "modes": results, "kind": "local actual-model HTTP smoke"}, indent=2)+"\n")


if __name__ == "__main__":
    main()
