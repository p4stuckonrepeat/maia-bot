import argparse
import collections
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import chess
import tournament as t


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"posture":"demo"}')

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        b = chess.Board(req["fen"])
        move = next(iter(b.legal_moves))
        time.sleep(.025)
        self.send_response(200)
        self.send_header("X-Pipeline", req["pipeline_version"])
        self.end_headers()
        self.wfile.write(json.dumps(dict(uci=move.uci(),style_version="tuned-v1")).encode())


class Tournament(unittest.TestCase):
    def test_schedule(self):
        rows = list(t.schedule())
        self.assertEqual(len(set(t.opening(line).fen() for _,_,line,_ in rows)), 100)
        self.assertEqual(set(collections.Counter((f,k) for _,f,_,k in rows).values()), {5})
        self.assertEqual(set(collections.Counter(k for *_,k in rows).values()), {25})

    def test_strength(self):
        pairs = [dict(actual=3000,games=[{"score":i%2}]*2) for i in range(100)]
        r = t.strength(pairs)
        self.assertEqual(r["uci_scale_estimate"], 3000)
        self.assertTrue(r["ci95"][0]<3000<r["ci95"][1])
        self.assertIsNone(t.fit(1,{2800:25}))
        self.assertEqual(t.histogram([20,21,51,101,201]),dict.fromkeys(t.BINS,.2))

    def test_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"human.pgn"
            p.write_text('[White "Sample"]\n[WhiteElo "3200"]\n[TimeControl "60+0"]\n\n'
                         '1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Re1 *\n')
            for historical in (True, False):
                self.assertEqual(t.references(p, {"player":"Sample"}, "hiraku", historical, 5)[0][1],"f1e1")
            with self.assertRaises(ValueError):
                t.references(p, {}, "tal", False, 5)

    @unittest.skipUnless(os.getenv("STOCKFISH"), "set STOCKFISH for local integration")
    def test_local(self):
        with tempfile.TemporaryDirectory() as folder, HTTPServer(("127.0.0.1",0),Handler) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            self.addCleanup(server.shutdown)
            args = argparse.Namespace(output=Path(folder)/"test.json",url="http://127.0.0.1:"+str(server.server_port),
                                      stockfish=os.environ["STOCKFISH"], label="test",sample=1,depth=4,
                                      pairs=1,reference=None)
            with t.engine(args.stockfish) as sf:
                self.assertGreaterEqual(t.judge_move(sf,chess.Board(),chess.Move.from_uci("a2a3"),5),0)
            with patch.dict(t.CLOCK, tal=.015, hiraku=.015):
                t.run(args)
                original = args.output.read_text()
                data = json.loads(original)
                self.assertTrue(data["complete"])
                self.assertEqual(sum(a["games"] for a in data["arms"].values()),8)
                self.assertTrue(all(a["flag_rate"]>=.5 for a in data["arms"].values()))
                with patch.object(t, "play",side_effect=AssertionError):
                    t.run(args)
                self.assertEqual(original,args.output.read_text())
