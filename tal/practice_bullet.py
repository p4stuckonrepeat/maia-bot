"""Move variety for disclosed Bullet practice sessions."""
import random

import chess

from tal.v10_policy import history_key
from tal.v11_tactics import Budget, ProofBudget, mate_one


def practice_choice(board, preferred, details, seed):
    if board.is_check() or any(
        proof.get("proven_mates") or proof.get("changed_move")
        for key in ("tactical_proofs", "initiative_tactical_proofs")
        if (proof := details.get(key))
    ):
        return preferred, None
    ranked = details.get("candidates", [])
    if not ranked or ranked[0]["uci"] != preferred.uci():
        return preferred, None
    peak = ranked[0]["probability"]
    eligible = [(preferred, peak)]
    budget = Budget(128, .008)
    for row in ranked[1:3]:
        probability = row["probability"]
        if probability < .60 * peak:
            break
        move = chess.Move.from_uci(row["uci"])
        if move not in board.legal_moves:
            continue
        child = board.copy(stack=True)
        child.push(move)
        try:
            if mate_one(child, budget) is None:
                eligible.append((move, probability))
        except ProofBudget:
            break
    if len(eligible) == 1:
        return preferred, None

    # Session and move history fix the sample across repeated requests.
    rng = random.Random(f"practice-bullet-v1:{seed}:{history_key(board)}")
    weights = [p ** 1.5 for _, p in eligible]
    index = rng.choices(range(len(eligible)), weights=weights, k=1)[0]
    return eligible[index][0], weights[index] / sum(weights)
