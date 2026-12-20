"""Paired bare-FEN/history audit of the production raw Maia sampler (no engine)."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import random
from statistics import mean, median
from time import perf_counter

import chess

from .audit import NAMES, PROFILES, exclusions, panel, token
from .history import position_history
from .signature import TEMPERATURE, choose_signature, signature_roots

TEMPERATURES = (.55, .65, .75, .85, 1.0)

METRICS = ("top1", "expected_hit", "model_nll", "sampler_nll_capped", "excluded")


class SamplerWeights:
    def __init__(self):
        self.probabilities = {}

    def choices(self, ranked, weights, k):
        total = sum(weights)
        self.probabilities = {row[1]: w / total for row, w in zip(ranked, weights)}
        return [ranked[0]]


def selector_probs(board, logp, root_count=6, *, other=None):
    """Reuse production raw/signature, including exact eligibility and tilt."""
    rng = SamplerWeights()
    roots = signature_roots(board, logp, root_count)
    top = choose_signature(roots, logp, other, rng=rng).move.uci()
    return top, rng.probabilities or {top: 1.0}


def evaluate(policy, label, rows, seed, root_count=6):
    for fen, played, game_id, ply, phase, history in rows:
        board, _ = position_history(fen, history)
        if played not in board.legal_moves:
            raise ValueError(f"Illegal label for {game_id}:{ply}")
        tasks = [(p, arm) for p in PROFILES for arm in ("fen", "history")]
        random.Random(int(token(seed, game_id, ply)[:16], 16)).shuffle(tasks)
        result, paired_logp = {}, {}
        for profile, arm in tasks:
            # Policy.logits is an lru_cache; remove entries, not the resident nets.
            policy.logits.cache_clear()
            started = perf_counter()
            logp = policy.logits(profile, fen, history if arm == "history" else None,
                                 use_opening_cache=False)
            paired_logp[(profile, arm)] = logp
            top, probs = selector_probs(board, logp, root_count)
            elapsed_ms = (perf_counter() - started) * 1000
            uci = played.uci()
            probability = probs.get(uci, 0.0)
            variants = {}
            for temp in TEMPERATURES:
                if temp == TEMPERATURE:
                    p = probability
                else:
                    weights = {move: prob ** (TEMPERATURE / temp) for move, prob in probs.items()}
                    p = weights.get(uci, 0.) / sum(weights.values())
                variants[temp] = (p, -math.log(max(p, 1e-12)))
            result[(profile, arm)] = dict(temperature_variants=variants, top1=int(top == uci), expected_hit=probability,
                model_nll=-logp[uci], sampler_nll_capped=-math.log(max(probability, 1e-12)),
                excluded=int(not probability), ms=elapsed_ms)
        for profile in PROFILES:
            peer = next(p for p in PROFILES if p != profile)
            for arm in ("fen", "history"):
                own = paired_logp[(profile, arm)]
                other = paired_logp[(peer, arm)]
                # HTTP seeded Signature computes peer logits whenever roots > 1.
                roots = signature_roots(board, own, root_count)
                top, probs = selector_probs(board, own, root_count,
                                            other=other if len(roots) > 1 else None)
                uci = played.uci()
                probability = probs.get(uci, 0.0)
                result[(profile, "signature_" + arm)] = dict(top1=int(top == uci),
                    expected_hit=probability, model_nll=-own[uci],
                    sampler_nll_capped=-math.log(max(probability, 1e-12)), excluded=int(not probability))
        yield label, game_id, phase, result


def compare(rows, left, right, seed, reps):
    """Game-weighted paired left-minus-right effect (resample games, not rows)."""
    groups = defaultdict(list)
    for _, game, _, r in rows:
        groups[game].append([r[left][m] - r[right][m] for m in METRICS])
    vectors = [tuple(map(mean, zip(*groups[k]))) for k in sorted(groups)]
    if not vectors:
        return None
    effects = dict(zip(METRICS, map(mean, zip(*vectors))))
    intervals = None
    if len(vectors) >= 10 and reps:
        randomizer = random.Random(seed)
        draws = [tuple(map(mean, zip(*randomizer.choices(vectors, k=len(vectors)))))
                 for _ in range(reps)]
        low, high = math.floor(.025 * (reps - 1)), math.ceil(.975 * (reps - 1))
        intervals = {m: (sorted(column)[low], sorted(column)[high])
                     for m, column in zip(METRICS, zip(*draws))}
    return dict(games=len(groups), effects=effects, descriptive_bootstrap95=intervals)


def temperatures(rows, label, seed):
    games = sorted({r[1] for r in rows}, key=lambda game:token("temperature split",seed,game))
    if len(games) < 2:
        return None
    dev_games = set(games[:max(1, min(len(games)-1, int(.6 * len(games))))])
    parts = ([r for r in rows if r[1] in dev_games], [r for r in rows if r[1] not in dev_games])
    def metrics(subset, arm):
        return {t:dict(expected_hit=mean(r[3][(label,arm)]["temperature_variants"][t][0] for r in subset),
                       sampler_nll_capped=mean(r[3][(label,arm)]["temperature_variants"][t][1] for r in subset))
                for t in TEMPERATURES}
    dev = {arm:metrics(parts[0],arm) for arm in ("fen","history")}
    selected = min(TEMPERATURES, key=lambda t:(dev["history"][t]["sampler_nll_capped"],abs(t-TEMPERATURE)))
    test = {arm:metrics(parts[1],arm) for arm in ("fen","history")}
    return dict(dev_games=len(dev_games), test_games=len(games)-len(dev_games),
        dev_all_temperatures=dev, selected_by_dev_history_nll=selected,
        locked_test={arm:dict(selected=table[selected], default=table[TEMPERATURE])
                     for arm,table in test.items()})


def summarize(rows, label, seed, reps):
    rows = [r for r in rows if r[0] == label]
    peer = next(p for p in PROFILES if p != label)
    summary = {}
    for key in [(p, arm) for p in PROFILES for arm in ("fen", "history")]:
        decisions = [r[3][key] for r in rows]
        if decisions:
            ms = sorted(x["ms"] for x in decisions)
            summary["/".join(key)] = {**{m:mean(x[m] for x in decisions) for m in METRICS},
                "p50_ms":median(ms), "p95_ms":ms[math.ceil(.95 * len(ms)) - 1]}
    return dict(positions=len(rows), games=len({r[1] for r in rows}),
        phases={phase:sum(r[2] == phase for r in rows) for phase in sorted({r[2] for r in rows})},
        cells=summary, temperature_split=temperatures(rows,label,seed),
        signature=dict(cells={"/".join((p,arm)):{
            m:mean(r[3][(p,"signature_"+arm)][m] for r in rows) for m in METRICS}
            for p in PROFILES for arm in ("fen","history")} if rows else {},
            own_history_minus_fen=compare(rows,(label,"signature_history"),(label,"signature_fen"),seed,reps),
            own_minus_peer={arm:compare(rows,(label,"signature_"+arm),(peer,"signature_"+arm),seed,reps)
                            for arm in ("fen","history")}),
        own_history_minus_fen=compare(rows, (label, "history"), (label, "fen"), seed, reps),
        own_minus_peer={arm:compare(rows, (label, arm), (peer, arm), seed, reps)
                        for arm in ("fen", "history")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for profile in PROFILES:
        parser.add_argument("--"+profile+"-pgn", type=Path)
    parser.add_argument("--exclude-pgn", action="append", default=[], type=Path)
    parser.add_argument("--games", type=int, default=20)
    parser.add_argument("--per-game", type=int, default=5)
    parser.add_argument("--min-ply", type=int, default=20)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--bootstrap", type=int, default=2000)
    parser.add_argument("--resident-fp32", action="store_true")
    args = parser.parse_args()
    if args.min_ply < 1 or min(args.games,args.per_game,args.threads) < 1 or args.bootstrap < 0:
        parser.error("Expected positive games, per-game, min-ply and threads; nonnegative bootstrap")
    paths = {p:getattr(args, p+"_pgn") for p in PROFILES if getattr(args,p+"_pgn")}
    if not paths:
        parser.error("Supply --tal-pgn and/or --hiraku-pgn")
    used_games, used_positions = exclusions(args.exclude_pgn)
    subsets = {p:panel(path,NAMES[p],used_games,used_positions,args.seed,args.min_ply,
                      args.games,args.per_game,history=True) for p,path in paths.items()}
    for profile, samples in subsets.items():
        if not samples:
            parser.error(f"No valid {profile} positions after exclusions")
    import torch
    from .policy import Policy
    torch.set_num_threads(args.threads)
    policy = Policy(resident_fp32=args.resident_fp32)
    for p in PROFILES:
        policy.logits(p, chess.STARTING_FEN, use_opening_cache=False)
    rows = [r for p,samples in subsets.items() for r in evaluate(policy,p,samples,args.seed)]
    print(json.dumps(dict(metrics_notes=dict(
        expected_hit="exact probability of human move under production raw/signature sampling",
        model_nll="negative log of untruncated Maia probability",
        sampler_nll_capped="negative log of sampler probability with 1e-12 floor",
        excluded="recorded move not eligible under sampler",
        validation="historical panel; checkpoint training overlap unknown",
        latency="uncached locally timed logits and raw selection, models warmed; not browser RTT; signature latency not measured"),
        selection=dict(seed=args.seed, min_ply=args.min_ply, games=args.games,
                       per_game=args.per_game, exclusions=len(args.exclude_pgn),
                       threads=args.threads, resident_fp32=args.resident_fp32),
        results={p:summarize(rows,p,args.seed,args.bootstrap) for p in paths}), indent=2))


if __name__ == "__main__":
    main()
