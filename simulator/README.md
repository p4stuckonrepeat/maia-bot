# Completed-session replay

Python 3.11+, standard library only. Run `python3 simulator/sessions.py games.jsonl > sessions.json` or pipe JSON lines to stdin. From Python call `results(iterable)` with completed games in chronological order.

Each input line may be a JSON string such as "W", "D" or "L" from one player's perspective. Plain outcomes form one session. Objects support explicit contiguous session identifiers and optional time spans.

```json
{"session":"one","result":"W","start":"2026-01-01T10:00:00Z","end":"2026-01-01T10:02:00Z"}
{"session":"one","result":"D","start":"2026-01-01T10:04:00Z","end":"2026-01-01T10:05:00Z"}
{"session":"two","result":"L","start":"2026-01-01T14:00:00Z","end":"2026-01-01T14:01:00Z"}
```

For timestamped data without session IDs, pass --gap-minutes with your chosen cutoff. A break at least that long begins a new group. Include UTC offsets. Elapsed duration includes within-session gaps. Observed runs end at every session boundary. WDL arrays use wins, draws, losses in that order. Draws earn half a point.

Score by game number includes observation counts because longer sessions contribute more late games. Thirds use equal outer sections, with leftover games in the middle. They exclude sessions shorter than three games and weight each eligible session equally. Changes are descriptive and cannot establish fatigue or causation. The replay has no network access, move selection, outcome generation or live controls.

Run tests with `cd simulator && python3 -m unittest -v test_sessions`.
