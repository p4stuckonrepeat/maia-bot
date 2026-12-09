"""Offline regression fixtures; no model download or service required."""
import chess
import pytest
import torch

from research.v6_tactical_cognition import (
    TacticalResidual, checking_mate_two, forced_mate_two, informative, mate_one,
    metrics, objective, tactical_labels, validate_action_space, fit,
)


def test_mating_witness_and_no_mutation():
    board = chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
    before = board.fen()
    assert "g6g7" in mate_one(board)
    labels = tactical_labels(board)
    assert labels["g6g7"]["mate_now"]
    assert board.fen() == before and not board.move_stack
    assert set(labels) == {m.uci() for m in board.legal_moves}


def test_defensive_counterexample():
    board = chess.Board()
    board.push_san("f3")
    board.push_san("e5")
    before = (board.fen(), list(board.move_stack))
    labels = tactical_labels(board)
    assert "d8h4" in labels["g2g4"]["opponent_mates"]
    assert not labels["g2g3"]["opponent_mates"]
    assert (board.fen(), list(board.move_stack)) == before
    assert checking_mate_two(board, chess.Move.from_uci("g2g3")) is None


def test_all_certificates_replay():
    board = chess.Board("7k/8/5K2/6Q1/8/8/8/8 w - - 0 1")
    for u, label in tactical_labels(board).items():
        if label["checking_mate_two"] is None:
            continue
        b = board.copy(stack=True)
        b.push_uci(u)
        proof = label["checking_mate_two"]
        assert set(proof) == {m.uci() for m in b.legal_moves}
        for reply, finish in proof.items():
            b.push_uci(reply)
            b.push_uci(finish)
            assert b.is_checkmate()
            b.pop()
            b.pop()


def row():
    return dict(h=torch.ones(64,8), idx=torch.tensor([1,2,3]),
                base=torch.tensor([1.,0.,-.5]), y=1, action_count=12000,
                moves=("a2a3","a2a4","b2b3"), game="fixture",
                labels={
                    "a2a3":dict(mate_now=False,opponent_mates=["h4e1"],checking_mate_two=None),
                    "a2a4":dict(mate_now=False,opponent_mates=[],checking_mate_two=None),
                    "b2b3":dict(mate_now=False,opponent_mates=[],checking_mate_two=None),
                })


def test_zero_residual_and_tactical_gradient():
    torch.manual_seed(0)
    r = row()
    model = TacticalResidual(8, r["action_count"])
    # Use nonconstant context for the synthetic feature fixture.
    r["h"] = torch.arange(8,dtype=torch.float32).repeat(64,1)
    assert torch.equal(model(r),r["base"])
    assert informative(r)
    assert metrics([r])["avoidable_mate_blunders"] == 1
    assert objective(model,r,True) > objective(model,r,False)
    loss = objective(model,r,True)
    loss.backward()
    assert model.action.weight.grad.abs().sum() > 0


def test_quiet_preparatory_mate():
    board = chess.Board("7k/8/5K2/8/6Q1/8/8/8 w - - 0 1")
    move = chess.Move.from_uci("g4g5")
    assert not board.gives_check(move)
    proof = forced_mate_two(board, move)
    assert proof and set(proof) == {"h8h7"}
    assert checking_mate_two(board, move) is None
    labels = tactical_labels(board)
    assert labels[move.uci()]["quiet_mate_two"] == proof
    b = board.copy(stack=True)
    b.push(move)
    b.push_uci("h8h7")
    b.push_uci(proof["h8h7"])
    assert b.is_checkmate()


def test_native_width_from_model_not_hardcoded():
    r = row()
    r["idx"] = torch.tensor([1, 8192, 11999])
    r["h"] = torch.arange(8,dtype=torch.float32).repeat(64,1)
    validate_action_space([r], 12000)
    model = fit([r], 17, True, 12000, epochs=1)
    assert model.action.num_embeddings == 12000
    assert torch.isfinite(model(r)).all()
    r["idx"] = torch.tensor([1, 8192, 12000])
    with pytest.raises(ValueError, match="outside verified policy width"):
        validate_action_space([r], 12000)
    with pytest.raises(ValueError, match="out of range"):
        model(r)
