import json
import os
import random
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock

from profiles.openings import sample_line

form_lock = Lock()


def daily_form():
    path = Path(os.getenv("FORM_FILE", "/tmp/maia-form.json"))
    with form_lock:
        today = datetime.now(timezone.utc).date().isoformat()
        data = json.loads(path.read_text()) if path.exists() else {}
        if today not in data:
            data = {today: random.uniform(.75, 1.35)}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(path)
        return data[today]


def clock_factor(ms):
    if ms is None or ms > 60000:
        return 1.0
    if ms >= 30000:
        return 1.5
    if ms >= 10000:
        return 2.5
    return 4.0 if ms >= 3000 else 8.0


@dataclass
class Game:
    mode: str
    seed: str
    # Missing means untried; an empty line is exhausted for that profile only.
    _opening_lines: dict[str, dict[str, str]] = field(default_factory=dict, init=False, repr=False)

    def opening(self, profile, board):
        if profile not in ("tal", "hiraku"):
            raise ValueError("Unknown opening profile")
        line = self._opening_lines.get(profile)
        if line == {}:
            return None
        key = board.fen().rsplit(" ", 2)[0]
        if line is None or key not in line:
            line = sample_line(profile, board, self.seed)
            self._opening_lines[profile] = line
        return line.get(key)


@lru_cache(maxsize=8192)
def game_for(session_id, number):
    return Game("reduced" if random.random() < .3 else "normal", secrets.token_hex(12))
