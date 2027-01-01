"""Regression from an isolated generated v61 game, not a live game."""
import chess
import pytest
from . import extension_play, toby_style
from pathlib import Path
import json

FIXTURE = {'history': ['d2d4', 'g8f6', 'c2c4', 'g7g6', 'b1c3', 'f8g7', 'e2e4', 'd7d6', 'g1e2', 'e8g8', 'e2g3', 'c7c5', 'd4d5', 'e7e6', 'f1e2', 'f8e8', 'e1g1', 'e6d5', 'e4d5', 'b8d7', 'h2h3', 'h7h6', 'c1e3', 'e8e3', 'f2e3', 'd8e7', 'd1d2', 'd7e5', 'f1f2', 'h6h5', 'a1f1', 'c8d7', 'g3e4', 'f6e4', 'c3e4', 'f7f5', 'e4c3', 'g7h6', 'f2f4', 'a8e8', 'a2a3', 'e5f7', 'e3e4', 'f5e4', 'f4e4', 'h6d2', 'e4e7', 'e8e7', 'e2d3', 'd2c3', 'b2c3', 'f7e5', 'f1f6', 'e5d3', 'f6g6', 'e7g7', 'g6d6', 'd3f4', 'g1f2', 'f4g2', 'f2f3', 'g2h4', 'f3e4', 'h4g6', 'd6f6', 'd7h3', 'd5d6', 'g6f8', 'f6f2', 'g7g5', 'e4f4', 'g5f5', 'f4g3', 'f5f2', 'g3f2', 'h3d7', 'f2e3', 'g8f7', 'e3e4', 'h5h4', 'e4f4', 'h4h3', 'f4g3', 'f8g6', 'a3a4', 'd7a4', 'g3h3', 'f7e6', 'h3g3'], 'fen': '8/pp6/3Pk1n1/2p5/b1P5/2P3K1/8/8 b - - 2 45', 'moves': ['g6h8', 'g6f8', 'g6e7', 'g6e5', 'g6h4', 'g6f4', 'e6f7', 'e6d7', 'e6f6', 'e6d6', 'e6f5', 'e6e5', 'a4e8', 'a4d7', 'a4c6', 'a4b5', 'a4b3', 'a4c2', 'a4d1', 'b7b6', 'a7a6', 'b7b5', 'a7a5'], 'raw': [0.00011210945734479431, 0.00018116210973910033, 9.243576759798578e-05, 0.052733837566788684, 8.648000225456914e-05, 9.0767015890636e-05, 0.0003721307193647167, 0.00041170085111545294, 0.00040219085117780746, 0.8206282248128385, 0.0006585220776506521, 0.0011635026017747776, 0.0013739079277403682, 0.01036025628095335, 0.04790575658134878, 3.737607347779503e-05, 0.025191001405030403, 0.005000652475453944, 0.0032722038183080246, 0.0005462510109106354, 0.0001548543786499887, 0.00015315262274006542, 0.029071523591848936], 'clock': 9.956014125836976}

@pytest.mark.parametrize("extension", [False, True])
@pytest.mark.parametrize("name,control,expected", [
    ("hikaru","bullet",(0.16353412296259498,0.4474765252802672)),
    ("hikaru","rapid",(0.026928561584090342,0.8918301817899053)),
    ("tal","bullet",(0.10667890030819097,0.7400540596224331)),
    ("tal","rapid",(0.00535360263524644,0.9895256600470983)),
])
def test_preparation_does_not_double_count_concrete_pawn_capture(extension,name,control,expected):
    b = chess.Board()
    for u in FIXTURE["history"]: b.push_uci(u)
    assert b.fen() == FIXTURE["fen"]
    moves = list(b.legal_moves)
    assert [m.uci() for m in moves] == FIXTURE["moves"]
    before = b.fen(), list(b.move_stack)
    clock = FIXTURE["clock"]
    w = toby_style.weights(b,moves,FIXTURE["raw"], clock if name=="hikaru" and control=="bullet" else None,control,toby_style.load_heads()[name])
    result = extension_play.adjust(name,b,moves,w,clock,control=control,extension=extension)
    probs = [x/sum(result) for x in result]
    assert all(r>0 or q==0 for r,q in zip(FIXTURE["raw"],probs))
    assert (probs[moves.index(b.parse_san("Ne5"))], probs[moves.index(b.parse_san("Kxd6"))]) == pytest.approx(expected,abs=1e-8)
    assert (b.fen(),list(b.move_stack)) == before
