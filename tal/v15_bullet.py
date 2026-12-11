"""Bounded Bullet follow-ups from forced lines and existing mate proofs."""
import chess

from tal.v11_policy import bullet_emergency_prior, immediate_choice
from tal.v11_tactics import Budget, ProofBudget, mate_one


def bullet_followups(board, own, search):
    after = board.copy(stack=True)
    after.push(own)
    if after.is_game_over(claim_draw=False):
        return []
    legal = list(after.legal_moves)
    proofs = [
        search.get("initiative_tactical_proofs", {}).get("proven_mates", {}),
        search.get("tactical_proofs", {}).get("proven_mates", {}),
    ]
    defenses = next((p[own.uci()] for p in proofs if p.get(own.uci())), [])
    if defenses:
        replies = {row["opponent"]: row["mate"] for row in defenses}
    elif len(legal) == 1:
        replies = {legal[0].uci(): None}
    else:
        return []

    guides = []
    for opponent in legal:
        uci = opponent.uci()
        if uci not in replies:
            continue
        future = after.copy(stack=True)
        future.push(opponent)
        if future.is_game_over(claim_draw=False) or future.can_claim_draw():
            continue
        reply = replies[uci]
        if reply is None:
            reply, _ = immediate_choice(future)
        if reply is None:
            # The next position is forced. Use the same cheap Bullet ranking
            # as the emergency path, with a completed immediate-mate check.
            prior = bullet_emergency_prior(future)
            reply = max(prior, key=prior.get)
            child = future.copy(stack=True)
            child.push_uci(reply)
            try:
                if mate_one(child, Budget(96, .004)) is not None:
                    continue
            except ProofBudget:
                continue
        if chess.Move.from_uci(reply) in future.legal_moves:
            guides.append({"after_move": own.uci(), "opponent": uci,
                           "reply": reply, "fen": future.fen()})
    return guides
