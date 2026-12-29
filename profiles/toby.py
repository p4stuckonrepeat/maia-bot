"""One local, serialized Toby 2.1 inference worker for practice Bullet."""
import json
import math
import os
import select
import subprocess
import time

import chess


class Prediction:
    """One position and one deadline. Late reads cannot consume another turn."""

    def __init__(self, worker, deadline):
        self.worker = worker
        self.deadline = deadline
        self.used = False

    def result(self, moves):
        if self.worker.pending is not self:
            return None
        values = self.worker.receive(moves, max(0., self.deadline - time.monotonic()))
        self.used = values is not None
        return values


class Toby:
    def __init__(self, directory):
        self.process = subprocess.Popen(
            ["node", "worker.mjs"], cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={"PATH": os.environ["PATH"], "OMP_NUM_THREADS": "1"})
        self.pending = None
        self.completed = 0
        try:
            if self.read(35) != b"ready\n":
                raise RuntimeError("Toby failed to start")
            board = chess.Board()
            if not self.predict(board, list(board.legal_moves), 60, 60, 60, timeout=15):
                raise RuntimeError("Toby warmup failed")
            self.completed = 0
        except BaseException:
            self.close()
            raise

    def available(self):
        if self.process.poll() is not None:
            return False
        # A late but readable reply will be drained on the next submit.
        # A child still silent six seconds past its deadline is wedged.
        pending = self.pending
        if pending and time.monotonic() > pending.deadline + 6:
            try:
                return bool(select.select([self.process.stdout], [], [], 0)[0])
            except (OSError, ValueError):
                return False
        return True

    def close(self):
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def read(self, timeout):
        stream = self.process.stdout
        if not select.select([stream], [], [], timeout)[0]:
            return None
        return stream.readline()

    def predict(self, board, moves, base, clock, opponent, timeout=.4, **options):
        prediction = self.submit(board, base, clock, opponent, timeout, **options)
        return prediction.result(moves) if prediction else None

    def submit(self, board, base, clock, opponent, timeout, *, rating=2799, control="bullet", increment=0):
        # Called serially by the worker thread. Never queue work behind
        # a timed-out turn or use a late result on a different board.
        try:
            if self.pending:
                if self.read(0) is None:
                    return None
                self.pending = None
            if self.process.poll() is not None:
                return None
            request = dict(fen=board.root().fen(), moves=[m.uci() for m in board.move_stack],
                           base=base, clock=clock, opponent=opponent, rating=rating, control=control, increment=increment)
            self.process.stdin.write(json.dumps(request).encode() + b"\n")
            self.process.stdin.flush()
            self.pending = Prediction(self, time.monotonic() + timeout)
            return self.pending
        except (OSError, ValueError, TypeError, OverflowError):
            return None

    def receive(self, moves, timeout):
        try:
            response = self.read(timeout)
            if response is None:
                return None
            self.pending = None
            dist = json.loads(response)
            if not isinstance(dist, dict) or set(dist) != {m.uci() for m in moves}:
                return None
            values = [float(dist[m.uci()]) for m in moves]
            if not all(math.isfinite(x) and x >= 0 for x in values) or abs(sum(values)-1) > 1e-5:
                return None
            self.completed += 1
            return values
        except (OSError, ValueError, TypeError, OverflowError):
            return None
