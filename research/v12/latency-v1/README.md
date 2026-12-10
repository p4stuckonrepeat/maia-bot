# V12 latency fix and arrow states

Live API 12.0.1-research was deployed successfully at commit 94d5687c043c6cc87f518000918b53d9468a65eb.
The six positions are the same selected training-archive mating opportunities as the earlier quick screen. Same live endpoint, Rapid, 600000 ms remaining, zero increment, full histories, fixed repertoire seed. These are not independent strength/Elo tests.

| End-to-end measure | Before | After |
|---|---:|---:|
| Median | 9.173 s | 0.059 s |
| First request | 12.683 s | 3.641 s |
| Warm requests, range | 0.321–10.839 s | 0.048–0.063 s |
| Same mating moves | 6 | 6 |

Before: the four slow positions evaluated 13, 62, 63 and 72 neural boards; search reported 6.082, 9.233, 8.979 and 10.782 seconds respectively. The first request had additional unlocalized overhead. No inference-only per-forward time was measured. Existing native batching, model-once startup, book-first behavior and historical cache remain intact.

After: all six took the legal proved-mate fast path with zero neural calls. Server-reported choose time was 2.434–12.757 ms. The first request still had substantial end-to-end overhead; this fix does not establish that network/startup latency is solved. Search remains active for ordinary positions. New server_total_ms, lock_wait_ms and policy_ms fields support further diagnosis. No hardware, weights, thread setting, Hikaru file or shared depth controller changed. Bullet bypasses the new mate preflight. If several mates exist, the preflight may select a different verified mating line.

119 Python regression tests passed after restoring existing test dependencies in the new workspace. Five new color-state tests and nine clock/compatibility tests passed for the client build.

Client colors: red premove suggestions stay red. They are shown only when the complete legal opponent-reply enumeration yields the same locally verified fast reply; incomplete work never certifies one. Blue conditional preparations require an explicit local forecast and legal future reply. The prepared move becomes green only after the actual expected opponent move, full FEN/counters, causal history, mode and seed match. Different replies discard the plan. Forecasts are currently limited to local book/forced/mate shortcuts, so arrows are absent when no supported preparation exists. No extra neural requests or automatic move execution are added. Actual Safari/iPhone end-to-end rendering remains unverified.
