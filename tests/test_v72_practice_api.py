"""HTTP regression tests: stateful opponent, position prediction, aggregate PGN review."""
import chess
import unittest
from fastapi.testclient import TestClient
from tal.v72_practice_api import create_app

class Tests(unittest.TestCase):
    def setUp(self):
        self.key="private-test-key-123456"
        self.calls=0
        def policy(b):
            self.calls+=1
            return sorted(m.uci() for m in b.legal_moves)[0]
        self.client=TestClient(create_app(policy,self.key))
        self.h={"X-API-Key":self.key}
    def start(self,side="white"):
        return self.client.post("/practice/new",headers=self.h,json={"side":side,"strength":"advanced"})
    def test_cors(self):
        c=TestClient(create_app(lambda b: "e2e4",self.key,cors_origins=["https://www.chess.com"]))
        origin={"Origin":"https://www.chess.com"}
        r=c.get("/health",headers=origin)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers.get("access-control-allow-origin"),origin["Origin"])
        r=c.options("/practice/new",headers={**origin,"Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"content-type,x-api-key"})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers.get("access-control-allow-origin"),origin["Origin"])
        r=c.post("/practice/new",headers=origin,json={})
        self.assertEqual(r.status_code,401)
        self.assertEqual(r.headers.get("access-control-allow-origin"),origin["Origin"])
        r=c.get("/analyze",headers=origin,params={"fen":chess.STARTING_FEN})
        self.assertEqual(r.status_code,401)
        self.assertEqual(r.headers.get("access-control-allow-origin"),origin["Origin"])
        r=c.get("/analyze",headers={**origin,**self.h},params={"fen":chess.STARTING_FEN})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers.get("access-control-allow-origin"),origin["Origin"])
        self.assertNotIn("access-control-allow-origin",c.get("/health",headers={"Origin":"https://unapproved.example"}).headers)
        with self.assertRaises(RuntimeError):create_app(lambda b: "e2e4",self.key,cors_origins=["*"])
    def test_auth(self):
        self.assertEqual(self.client.post("/practice/new",json={}).status_code,401)
        self.assertEqual(self.client.post("/practice/new",headers={"Authorization":"Bearer "+self.key},json={}).status_code,200)
    def test_stateful_legal_play(self):
        s=self.start().json()
        self.assertEqual(s["moves"],[])
        gid=s["game_id"]
        bad=self.client.post("/practice/move",headers=self.h,json={"game_id":gid,"move":"e2e5"})
        self.assertEqual(bad.status_code,400)
        r=self.client.post("/practice/move",headers=self.h,json={"game_id":gid,"move":"e2e4"})
        self.assertEqual(r.status_code,200)
        data=r.json();b=chess.Board()
        for u in data["moves"]:b.push_uci(u)
        self.assertEqual(b.fen(),data["fen"])
        self.assertEqual(len(data["moves"]),2)
        self.assertEqual(data["tal_move"]["by"],"tal")
    def test_black(self):
        s=self.start("black").json()
        self.assertEqual(len(s["moves"]),1)
        self.assertEqual(s["tal_move"]["by"],"tal")
    def test_position_prediction(self):
        for route in ("/analyze","/study"):
            payload={"fen":chess.STARTING_FEN,"moves":["e2e4","e7e5"]}
            self.assertEqual(self.client.post(route,json=payload).status_code,401)
            r=self.client.post(route,headers=self.h,json=payload)
            self.assertEqual(r.status_code,200)
            board=chess.Board()
            for u in payload["moves"]:board.push_uci(u)
            self.assertEqual(r.json()["fen"],board.fen())
            self.assertTrue(r.json()["move_recommendations"])
            move=chess.Move.from_uci(r.json()["uci"])
            self.assertIn(move,board.legal_moves)
            self.assertEqual(r.json()["best"],board.san(move))
            self.assertEqual(r.headers.get("cache-control"),"no-store")
            for k in ("candidates","tal_move"):
                self.assertNotIn(k,r.json())
            self.assertEqual(self.client.post(route,headers=self.h,json={"fen":"invalid"}).status_code,400)
            self.assertEqual(self.client.post(route,headers=self.h,json={"moves":["e2e5"]}).status_code,400)
        self.assertEqual(self.client.post("/analyze",headers=self.h,json={"fen":chess.STARTING_FEN,"pgn":"1. e4 *"}).status_code,422)
        self.assertEqual(self.client.post("/practice/new",headers=self.h,json={"fen":chess.STARTING_FEN}).status_code,422)
        self.assertEqual(self.calls,2)
    def test_compatibility_fields(self):
        data=self.start("black").json()
        self.assertIn("conditioning_elo",data)
        self.assertIsNone(data["conditioning_elo"])
        self.assertIn("policy",data["tal_move"])
        self.assertIsNone(data["tal_move"]["policy"])
        health=self.client.get("/health").json()
        self.assertIn("study",health)
        self.assertIn("analysis",health)
        self.assertTrue(health["external_game_analysis"])
    def test_fen_study(self):
        params={"fen":chess.STARTING_FEN}
        self.assertEqual(self.client.get("/analyze",params=params).status_code,401)
        r=self.client.get("/analyze",headers=self.h,params=params)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["fen"],chess.STARTING_FEN)
        self.assertEqual(r.json()["mode"],"position_study")
        self.assertTrue(r.json()["move_recommendations"])
        move=chess.Move.from_uci(r.json()["uci"])
        board=chess.Board()
        self.assertIn(move,board.legal_moves)
        self.assertEqual(r.json()["best"],board.san(move))
        self.assertEqual(r.headers.get("cache-control"),"no-store")
        for k in ("moves","eval","candidates","tal_move"):
            self.assertNotIn(k,r.json())
        self.assertEqual(self.client.get("/analyze",headers=self.h,params={"fen":"invalid"}).status_code,400)
        self.assertEqual(self.client.get("/analyze",headers=self.h,params={"fen":"8/8/8/8/8/8/8/8 w - - 0 1"}).status_code,400)
        self.assertEqual(self.client.get("/analyze",headers=self.h,params={**params,"pgn":"1. e4 *"}).status_code,422)
        self.assertEqual(self.client.get("/analyze",headers=self.h).status_code,422)
        self.assertEqual(self.calls,1)
    def test_terminal_position(self):
        board=chess.Board()
        for san in ("f3","e5","g4","Qh4#"):board.push_san(san)
        r=self.client.get("/analyze",headers=self.h,params={"fen":board.fen()})
        self.assertEqual(r.status_code,200)
        self.assertIsNone(r.json()["uci"])
        self.assertIsNone(r.json()["best"])
        self.assertEqual(r.json()["source"],"END")
        self.assertEqual(self.calls,0)
    def test_get_completed_review(self):
        params={"pgn":"1. f3 e5 2. g4 Qh4# 0-1","max_positions":1}
        self.assertEqual(self.client.get("/analyze",params=params).status_code,401)
        r=self.client.get("/analyze",headers=self.h,params=params)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.headers.get("cache-control"),"no-store")
        post=self.client.post("/analyze",headers=self.h,json=params)
        self.assertEqual(r.json(),post.json())
        self.assertEqual(self.client.get("/analyze",headers=self.h,params={"pgn":"1. e4 *"}).status_code,400)
        self.assertEqual(self.client.get("/analyze",headers=self.h,params={**params,"max_positions":9}).status_code,422)
    def test_completed_aggregate_only(self):
        r=self.client.post("/review",headers=self.h,json={"pgn":"1. f3 e5 2. g4 Qh4# 0-1","max_positions":1})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["positions_reviewed"],1)
        for k in ("review","best","uci","candidates","fen"):
            self.assertNotIn(k,r.json())
        self.assertEqual(self.client.post("/review",headers=self.h,json={"pgn":"1. e4 *"}).status_code,400)
    def test_rollback(self):
        def fail(b):raise ValueError("test")
        c=TestClient(create_app(fail,self.key))
        s=c.post("/practice/new",headers=self.h,json={}).json()
        self.assertEqual(c.post("/practice/move",headers=self.h,json={"game_id":s["game_id"],"move":"e2e4"}).status_code,503)
        self.assertEqual(c.get("/session/"+s["game_id"],headers=self.h).json()["moves"],[])
if __name__=="__main__":unittest.main()
