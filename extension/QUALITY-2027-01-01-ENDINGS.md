# Toby three-piece endings | Offline review

Recommend the incremental patch for staging. The threshold of three seconds is an explicit design choice for the requested Bullet scenario. Evaluate it more broadly before release. No branch was pushed or deployed.

## Baseline and scope

Production 5b87a05c4cbf693380285c4507c9c59e8591d807 plus the supplied four-patch series ending 51432e7b08bbb7a4066a96a6c5827c292064034e (input SHA-256 b94686c8b93c452dbc947f211d9ca56bda6d64eaf78b61e7d6729d4e547b3eec). Incremental local commit 02e4778771c13d456a5acded745a0aa5272b2f18 changes only profiles/extension_play.py and adds profiles/test_conversion.py. Verified git apply --check. All 123 selected tests passed with installed Toby, including clock routing, zero support, forced mate, defense and 76 subtests. Two dependency warnings.

The extension keeps both safe major promotions against a lone king, prioritizing the queen only in selected Bullet with an observed 0–3 seconds inclusive. Zero is an observed boundary input, not permission to move after flagging. Missing time does not trigger urgency, even with model clock interpolation. Rapid keeps both. The threshold applies to Bullet generally because the selector does not receive increment. Only 1+0 Bullet and 10+0 Rapid were measured. A stalemating or legally capturable queen cannot override a safe rook. When holding the only major, avoid immediate stalemate or its loss if a supported alternative exists. A defending king takes a free last major. Existing immediate mate and avoidable-loss safeguards still apply. No arbitrary premoves, model, timing, network or runtime tablebase additions.

## What the tablebases establish

62 legal roots including 48 seeded samples (20270101) and 14 constructed cases, each mirrored by color, both presets. Bare FENs at move 51, halfmove clock zero. Recovered original frozen Toby 2.1 inputs for Hikaru 1+0 at 8s and Tal 10+0 at 90s, both clocks equal. Replayed both selectors with integrated observed clock handling. All results below are means of normalized move probability in percent. Syzygy proves the outcomes of individual moves under optimal continuation. Group means describe this development sample only.

| Metric per preset | Rows | Hikaru before → after | Tal before → after |
|---|---:|---:|---:|
| Preserve win |54|96.35 → 98.00|97.15 → 99.40|
| Preserve draw |42|97.47 → 98.69|96.29 → 96.67|
| Minimize winning DTZ |36|66.16 → 68.63|64.40 → 67.77|
| Maximize losing DTZ |20|59.90 unchanged|60.44 unchanged|
| Allow next-move mate in losses |28|0 unchanged|0 unchanged|
| Only rook promotion wins |2|69.39 → 100|40.14 → 100|
| Save draw by taking rook |2|86.66 → 100|95.76 → 100|

No paired WDL-preservation decrease. DTZ measures plies to the next zeroing move or mate. Pawn moves can reset DTZ before conversion. All forced losses remain losses. All 104 four-piece decision distributions matched exactly, including defended races. The rook-stop draw at 8/8/8/8/8/6k1/R6p/4K3 w - - 0 51 and mirror remains weak for Tal at 30.97% against Hikaru's rounded 100%. Only Ra3+ and Rxh2 preserve the draw in the white orientation. The patch does not solve opposition, long repetition or fifty-move constraints.

## Clock test and short played lines

An additional 32 root policies came from the checksum-verified worker, crossing both presets and both controls on four deliberately selected promotion positions and their mirrors. Each pair uses the same raw policy and style head. Supplied clock inputs are simulated observations of 3s in Bullet and 90s in Rapid. Both policies received the same clock in each pair. No historical clock values were inferred.

| Preset and mode | Win-preserving mass across 8 rows | Queen probability on short fixture | Observed three-ply mates via queen out of 200 |
|---|---:|---:|---:|
| Hikaru Bullet |82.94 → 100|89.59 → 100|184 → 200|
| Tal Bullet |86.53 → 100|95.49 → 100|191 → 200|
| Hikaru Rapid |74.86 → 100|97.31 → 98.97|192 → 197|
| Tal Rapid |84.85 → 100|96.58 → 98.80|194 → 199|

For 8/1P6/8/8/8/8/8/k1K5 w - - 0 51 the line b7b8q a1a2 b8b2 ends in checkmate. Syzygy gives 2 more plies after queening versus 14 after rook promotion. With identical Bullet inputs and only the observed selector clock varied, after-patch queen mass at unknown or 3.01s was 95.12% Hikaru and 98.13% Tal, rising to 100% at 3s or zero. The clock tie-break affects speed here. Win preservation mainly comes from the general conversion filter. Faster queen conversion is a heuristic outside verified positions.

Each orientation used 100 paired seeded draws, legal board pushes, the only legal reply and a second history-conditioned Toby prediction at the same fixed clocks. Nonqueen starts were censored after one ply, never scored as losses. These are short branch completions on one mirrored fixture, not full-game rates or independent positions. No head-to-head comparison with the historical Hikaru setup experiment is warranted. Its 13 exposed decisions differ and setup probability alone cannot establish conversion.

## Cost and reproduction

Median selector process CPU for three-piece rows was 1.677 → 1.595 ms, median paired difference −0.053 ms. Four-piece controls 2.509 → 2.455 ms, paired −0.007 ms. Six alternating timed calls per side per row after warmup. No additional median cost detected. Variation on identical controls illustrates measurement noise. Excludes inference, HTTP and tablebase scoring.

Use two isolated copies of the integrated baseline, applying toby-conversion.patch only in trial. Copy audit_endings.py from this archive into players/ in both. Set E, TB, BASE and TRIAL to absolute evidence, Syzygy, integrated and trial directories. Python 3.12, chess 1.11.2, NumPy 2.3.5 and repository profile dependencies. Tables from niklasf/python-chess data/syzygy/regular, exact names and hashes in tables.sha256. Replay requires no inference. Optional captures use the repository's pinned players/toby worker and install script with Node 24.22.3, replacing raw evidence only in a fresh copy.

```sh
export PYTHONPATH=.
cd "$BASE"
python -m players.audit_endings "$E" --tables "$TB" --label baseline
cd "$TRIAL"
python -m players.audit_endings "$E" --tables "$TB" --label proposed --compare
python "$E/clock.py" score "$BASE" "$TB"
python "$E/cpu.py" "$BASE"
TOBY_DIR=/tmp/toby python -m pytest -q profiles/test_{conversion,extension_play,clock_mode,alter_egos,book_isolation,server_plans,toby,toby_style,player_history}.py
```

Optional capture commands are python -m players.audit_endings "$E" --capture "$TOBY_DIR" and python "$E/clock.py" capture "$TOBY_DIR". The clock script writes beside itself. Sequence columns are name, mode, FEN, patched flag, draw index, moves, result. CPU rows are tag, FEN, name, baseline and trial microseconds.

## Dot integration verification

The original experiment was extension-only. For isolated hosted practice as well as the Play Bots extension, enable the same three-piece conversion protection in both paths; retain their existing unrelated style differences. No live games, new service, external engine, runtime tablebase or network requirement. The selector still uses the selected time mode and observed clock; 3s urgency is an explicit heuristic for Bullet. Zero is treated as an observed boundary test, not permission to move after a flag.

Root replayed all 248 frozen pairs with the stored Syzygy move labels: the extension baseline and proposed distributions matched the independent report to 1e-12; the hosted-practice path also preserved or improved the outcome mass in every row, with the same aggregate percentages. 496 mode-path pairs, 48 changed distributions per path; all 104 four-piece rows per path unchanged. Verification reuses archived tablebase labels rather than claiming new tablebase coverage. No result or Elo claim extends beyond these positions. Tests now exercise both paths, both colors, both modes, known/unknown/zero and 3.01s clocks. 128 passed, one skipped, 148 subtests passed on the selected Toby and authenticated isolated-practice test suite. An additional legacy service collection requires PyTorch, not installed; it was excluded, not claimed passing.

The earlier separate bare-king Hikaru mate-setup experiment is not stacked into this patch. The Tal audit confirmed no reliable advantage for removing the forcing-check preference, and recommended retaining the clock-aware Tal selector (147 decisions, 20 identical paired three-turn continuations, no independent event holdout). The four-piece rook-versus-pawn draw remains uncovered at Tal 30.97%. These results do not prove full-game strength or human resemblance improved. Keep local until explicit publication approval.
