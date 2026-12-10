# Concrete Bullet tactical repair

Source backend: **11.0.3-research**, experimental, not deployed to the live v10
service. This diagnostic uses a known loss as development evidence.

## Failure and repair

The Bullet profile performs one neural root evaluation and no neural
continuation search. Its tactical guard previously checked opponent mate in
one, while skipping checking-mate-in-two threats and attacks. Blitz also
skipped the defensive checking-mate-in-two test. Thus a legal proof already
available to slower modes could not reject certain short forced losses.

The fix lets **every mode use the remainder of its existing tactical budget**
for these proofs. Immediate refutations still run first. Node, root and soft
time ceilings are unchanged: Bullet is 96 nodes, 2 examined roots, 6ms soft
time. Only a completed proof changes probabilities. Otherwise native
preferences remain; there are no random replacements, material bonuses or
external-engine evaluations. Book, sole-legal-move and immediate-mate fast
paths remain in the selector.

## Recorded example

The original `relative-strength-v1/bullet-scandinavian_qa5-black.json` selected
**40...Kb4** at ply79. White can force **41.Rb6+ Ka5 42.Rc5#**; Ka5 is Black's
only legal defense to Rb6+. The native root probability for Kb4 was about
0.3646, versus 0.1536 for Ka6. The updated guard proves the refutation and
selects **40...Ka6**. An independent exhaustive check of this small threat class
finds no checking mate in two after Ka6. That does not prove Ka6 wins, draws,
or avoids every longer loss.

`fixture.json` preserves the full causal history, original native probability
distribution, old guard output, source commit and recorded-game SHA256.
`replay.json` records ten actual timed calls of the new guard: **10/10** select
Ka6, with approximately **2.4ms median / 2.7ms maximum** guard time on this CPU.
The model was evaluated once to capture the fixture; replay does not rerun it.
These are guard timings, not complete decision or phone/API latency. A busy
machine may exhaust the soft allowance earlier. The tests isolate node
correctness from machine load and verify every defense in the proof.

## Reproduce

From the repository root with chess==1.11.2 installed:

```bash
PYTHONDONTWRITEBYTECODE=1 python -m research.v11.replay_strength_fix
PYTHONDONTWRITEBYTECODE=1 python -m unittest tests.test_v11_tactics -v
```

The tests also demonstrate a proved attacking mate in two overriding the
higher native prior in Bullet, and an interrupted proof preserving preferences.
The complete 94-test Python regression suite passed.

This is a post-hoc fix on a known failure, **not an Elo estimate, replayed game
win, independent holdout, Tal identity test or platform-detection result**.
The preceding 16-game Bullet score describes the old source snapshot only.
The four-game Rapid pilot continues in its unchanged checkout; no new match,
training sweep or automatic follow-up was launched for this repair.
