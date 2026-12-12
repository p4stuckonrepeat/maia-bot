"""Measure both processes, separating speculative hits from misses."""
import time
import statistics
import chess
import psutil
from profiles import server as api

def measure():
    proc = psutil.Process()
    b = chess.Board()
    samples = []
    peak = 0
    for i in range(13):
        t = time.monotonic()
        api.policy.logits("hiraku", b.fen())
        lines = api.search(b, 3190, 100)
        fresh = round(1000 * (time.monotonic() - t))
        pv = max(lines, key=lambda pair: len(pair[0]))[0]
        if len(pv) < 2:
            raise RuntimeError("Need a predicted reply")
        t = time.monotonic()
        api.predict("hiraku", b.copy(), pv)
        warm = round(1000 * (time.monotonic() - t))
        for m in pv[:2]:
            b.push(m)
        hits = api.policy.logits.cache_info().hits
        t = time.monotonic()
        api.policy.logits("hiraku", b.fen())
        api.search(b, 3190, 100)
        cached = round(1000 * (time.monotonic() - t))
        assert api.policy.logits.cache_info().hits > hits
        peak = max(peak, sum(p.memory_info().rss for p in [proc]+proc.children())//2**20)
        if i:
            samples.append((fresh, warm, cached))
        else:
            print("Cold ms", fresh)
        api.policy.logits.cache_clear()
    print("Combined sampled peak MiB", peak)
    for name, xs in zip(("miss+SF", "predict", "hit+SF"), zip(*samples)):
        print(name, "median/max ms", statistics.median(xs), max(xs))

if __name__ == "__main__":
    try:
        measure()
    finally:
        if api.engine:
            api.engine.quit()
