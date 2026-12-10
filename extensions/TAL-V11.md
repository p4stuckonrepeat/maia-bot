# Tal v11 client: conditional instant replies

This client is an advisory overlay. It does not click, execute moves, queue
website-native premoves, hide itself, or claim to be undetectable.

In Bullet, after showing a move it briefly prepares conditional replies for
possible opponent responses. Only the existing local fast paths are cached:
sole legal responses, mate in one, and recorded Tal opening moves. Other
positions continue through normal analysis; no arbitrary move is invented.

A plan is consumed only when the full initial FEN, complete move history,
resulting FEN (including counters/rights), repertoire seed and mode match.
The move must still be legal and the position must pass the local draw check.
Different opponent moves, navigation, mode changes and game contexts invalidate
stale plans. The UI labels a verified conditional suggestion **Instant**.

Preparation is bounded to a short background slice and 64 cached entries. It
adds no API requests. Unprepared branches fall back to ordinary analysis.
It does not predict every opponent response or improve neural strength.

The client version is separate from the backend version. It remains compatible
with the configured existing API. It does not deploy the v11 research backend
or change its model weights; its live backend version is read from health.

Build:

```bash
python extensions/build_v11.py --output /path/Tal-v11.user.js
```

An optional `--key-source` accepts the user's existing private configured
script. Never commit a configured output. Public source keeps the API key blank.
