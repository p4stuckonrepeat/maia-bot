# Caruana Bullet decision review

These are reconstructed choices in complete local games. The v23 PGN has no clocks. Its estimates use the median by ply capped by the starting budget. Actual draws from the sampler can differ. The v24 clocks are from the preceding turn of the same side, rounded to milliseconds.

Quick is the tactical Bullet policy. Position is the Caruana network with its opening prior. Prior combines them. Value estimates expected points after bounded reply review. Other numeric columns before Material are normalized probabilities at the named stage. A dash means no value review for that move. Material is the bounded capture and promotion balance in pawn units. It can miss checks, compensation and distant threats. Lines in the notes are alternatives for practice, without engine adjudication.

## v23 game 1 · A rook detour

Played **23.Ra2** with 40.572 seconds (estimated).

FEN `2r2r1k/p3b1pb/Pq2pp1p/1p1p4/1PpPn3/R1P1PN1P/4BPPB/Q4RK1 w - - 2 23`

Recent moves `b3d2 c6c5 d2f3 c5c4 b2b3 d7f6 b3b4 f6e4 a1a3 f7f6 d1a1 g8h8`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Bd1 | 0.076 | 0.572 | 0.504 | 0.351 | 0.532 | 0.515 | 0.515 | 0 |
| Qb2 | 0.187 | 0.068 | 0.100 | 0.350 | 0.127 | 0.137 | 0.137 | 0 |
| Rd1 | 0.291 | 0.057 | 0.097 | 0.318 | 0.112 | 0.118 | 0.118 | 0 |
| Ra2 | 0.000 | 0.086 | 0.070 | 0.354 | 0.123 | 0.129 | 0.129 | 0 |
| Qc1 | 0.000 | 0.069 | 0.058 | 0.350 | 0.105 | 0.101 | 0.101 | 0 |

After Ra3 and Qa1, Ra2 consumes another tempo. Bd1 keeps the rook on the third rank and can meet ...Rg8 with Bc2. The alternative was already favored. A three-move sequence alone cannot establish that White had no plan.

## v23 game 1 · An extended win

Played **68.Qe6+** with 7.08 seconds (estimated).

FEN `8/8/7p/5K2/2k3P1/4Q2P/8/8 w - - 9 68`

Recent moves `e6e7 b4c5 e7e8q c5d4 e8d7 d4c3 d7c6 c3d3 c6e4 d3c3 e4e3 c3c4`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qxh6 | 0.098 | 0.236 | 0.225 | 1.000 | 0.502 | 0.466 | 0.466 | 1 |
| Qf4+ | 0.179 | 0.101 | 0.125 | 1.000 | 0.294 | 0.321 | 0.321 | 1 |
| Kg6 | 0.000 | 0.136 | 0.094 | – | – | – | 0.000 | 0 |
| Qe6+ | 0.085 | 0.065 | 0.072 | 1.000 | 0.204 | 0.213 | 0.213 | 1 |

After the checking run, Qxh6 removes the last opposing pawn. Qe6+ kept the king moving. All three shortlisted moves had near-unit value and the four-piece shortcut never ran. V24 takes the pawn.

## v23 game 4 · A pawn race starts

Played **17...Nxa4** with 47.874 seconds (estimated).

FEN `2kr1b1r/1b3ppp/p3p1P1/q1np4/Np1N4/1P1B3Q/P1P3PP/2KRR3 b - - 0 17`

Recent moves `f6e4 d2e3 c8b7 f1d3 d7c5 h1e1 d6d5 e3h3 e4g5 f4g5 e8c8 g5g6`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Nxa4 | 0.039 | 0.590 | 0.442 | 0.444 | 0.746 | 0.750 | 0.871 | 1 |
| fxg6 | 0.427 | 0.242 | 0.363 | 0.349 | 0.254 | 0.250 | 0.129 | 0 |
| hxg6 | 0.003 | 0.052 | 0.045 | 0.231 | 0.000 | 0.000 | 0.000 | -1 |
| f5 | 0.217 | 0.016 | 0.029 | 0.238 | 0.000 | 0.000 | 0.000 | 0 |
| Nxd3+ | 0.022 | 0.016 | 0.019 | 0.225 | 0.000 | 0.000 | 0.000 | 0 |

Consider ...fxg6 before taking on a4. The quick policy likes it, yet the position policy and value prefer ...Nxa4. The difference is not proof of a forced rescue.

## v23 game 4 · A useful refusal

Played **21...Qc3+** with 42.678 seconds (estimated).

FEN `2kr1b1r/1b3Ppp/p3R3/3p4/1p1N4/3B3Q/2PK2PP/q2R4 b - - 2 21`

Recent moves `e4g5 f4g5 e8c8 g5g6 c5a4 b3a4 a5a4 g6f7 a4a2 e1e6 a2a1 c1d2`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qxd4 | 0.486 | 0.599 | 0.578 | 0.392 | 0.668 | 0.698 | 0.000 | 2 |
| Qc3+ | 0.514 | 0.387 | 0.403 | 0.249 | 0.332 | 0.302 | 1.000 | 0 |
| Qxd1+ | 0.000 | 0.002 | 0.002 | 0.014 | 0.000 | 0.000 | 0.000 | -4 |
| Qb2 | 0.000 | 0.001 | 0.001 | 0.086 | 0.000 | 0.000 | 0.000 | -1 |
| Qa4 | 0.000 | 0.001 | 0.001 | 0.065 | 0.000 | 0.000 | 0.000 | -1 |

The higher-value ...Qxd4 allows Re4+ followed by Rxd4. The checking-fork review correctly diverts play to ...Qc3+ and keeps checking chances.

## v23 game 4 · A false blockade

Played **28...Rxc5** with 32.88 seconds (estimated).

FEN `1kr5/1b3Ppp/p7/2Np4/1p6/3B4/2P1K1PP/3R4 b - - 0 28`

Recent moves `c8b8 h3h4 c3c7 e6e8 f8c5 h4d8 c7d8 e8d8 h8d8 d4e6 d8c8 e6c5`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rxc5 | 0.471 | 0.281 | 0.438 | 0.001 | 0.468 | 0.600 | 0.600 | -5 |
| Rf8 | 0.000 | 0.421 | 0.274 | 0.000 | 0.286 | 0.234 | 0.234 | 0 |
| Kc7 | 0.000 | 0.116 | 0.090 | 0.003 | 0.119 | 0.085 | 0.085 | -1 |
| Bc6 | 0.000 | 0.051 | 0.045 | 0.001 | 0.068 | 0.044 | 0.044 | -2 |
| Ka7 | 0.000 | 0.041 | 0.037 | 0.001 | 0.059 | 0.038 | 0.038 | -1 |

...Rxc5 f8=Q+ Rc8 Qxc8+ Bxc8 leaves White a rook ahead. ...Rf8 invites Nd7+ and ...Kc7 allows Ne6+. Consider ...Ka7, keeping the rook on c8 to answer f8=Q with ...Rxf8. ...Bc6 is also retained. White remains better.

## v23 game 6 · Retreat under pressure

Played **15...Bd6** with 6 seconds (estimated).

FEN `r1bqr1k1/1p3ppp/p4n2/3pb3/1P3P2/P1NBP2P/1B4P1/R2Q1RK1 b - - 0 15`

Recent moves `b4c5 h2h3 f8e8 a2a3 a7a6 b2b4 c5d6 c1b2 c6e5 f3e5 d6e5 f2f4`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Bxc3 | 0.542 | 0.454 | 0.542 | 0.459 | 0.512 | 0.512 | 0.464 | 1 |
| Bc7 | 0.074 | 0.282 | 0.214 | 0.523 | 0.325 | 0.325 | 0.388 | 0 |
| Bd6 | 0.327 | 0.094 | 0.120 | 0.443 | 0.164 | 0.164 | 0.148 | 0 |

The f-pawn attacked the bishop. ...Bc7 preserves the diagonal without returning to d6. ...Bxc3 is a plausible exchange. It would be misleading to call the retreat unforced.

## v23 game 6 · Counterplay before safety

Played **20...a5** with 6 seconds (estimated).

FEN `r2qrbk1/1p3ppp/p3bn2/3p4/NP1B1P2/P2BPQ1P/6P1/3RR1K1 b - - 10 20`

Recent moves `d6e5 f2f4 e5d6 d1f3 d6f8 a1d1 d8b6 f1e1 c8e6 c3a4 b6d8 b2d4`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rc8 | 0.111 | 0.213 | 0.244 | 0.334 | 0.465 | 0.465 | 0.578 | 0 |
| a5 | 0.000 | 0.284 | 0.204 | 0.257 | 0.479 | 0.479 | 0.377 | 0 |
| b5 | 0.053 | 0.155 | 0.159 | – | – | – | 0.000 | 0 |
| Qe7 | 0.200 | 0.013 | 0.025 | 0.231 | 0.056 | 0.056 | 0.044 | 0 |

...Rc8 clears the a8 target before Nb6. The sampled ...a5 leaves a choice between saving the rook and pushing the pawn. This is a choice problem.

## v23 game 6 · Ignoring an attack

Played **21...axb4** with 6 seconds (estimated).

FEN `r2qrbk1/1p3ppp/1N2bn2/p2p4/1P1B1P2/P2BPQ1P/6P1/3RR1K1 b - - 1 21`

Recent moves `e5d6 d1f3 d6f8 a1d1 d8b6 f1e1 c8e6 c3a4 b6d8 b2d4 a6a5 a4b6`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rb8 | 0.599 | 0.413 | 0.506 | 0.152 | 0.598 | 0.482 | 0.482 | 0 |
| axb4 | 0.145 | 0.535 | 0.425 | 0.128 | 0.402 | 0.518 | 0.518 | -1 |
| Ra7 | 0.240 | 0.028 | 0.039 | – | – | – | 0.000 | 0 |

...Rb8 saves the attacked rook. ...axb4 Nxa8 bxa3 instead seeks a passer. The two-move shortlist contains the defense, with no decisive value separation. The short clock is an upper bound.

## v24 game 1 · A useful exchange

Played **38.Ra3** with 27.494 seconds on the pre-move clock.

FEN `8/P5pk/6np/2QpP3/r2P4/5R1P/5BPK/1q6 w - - 1 38`

Recent moves `a4a5 b7a7 b3b4 e7g6 c3c6 e4b1 c6c5 a7b7 a5a6 b7b4 a6a7 b4a4`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Ra3 | 0.000 | 0.565 | 0.358 | 0.994 | 0.467 | 0.528 | 0.528 | 0 |
| Rf7 | 0.510 | 0.183 | 0.314 | 0.917 | 0.263 | 0.225 | 0.225 | 0 |
| Qxd5 | 0.158 | 0.104 | 0.139 | 0.928 | 0.092 | 0.091 | 0.091 | 0 |
| e6 | 0.071 | 0.088 | 0.101 | 0.984 | 0.141 | 0.127 | 0.127 | 0 |
| Qc7 | 0.014 | 0.015 | 0.018 | 0.980 | 0.037 | 0.029 | 0.029 | 0 |

After a6 and a7, Ra3 Rxa3 Qxa3 clears the way to promote. The strategic policy recovered Ra3 despite negligible quick support.

## v24 game 4 · Shifting pressure

Played **24...Rgf4** with 38.857 seconds on the pre-move clock.

FEN `5rk1/1pp5/2npp2p/p3p3/4P1r1/P1PP2q1/1P1N1RPN/3Q1RK1 b - - 8 24`

Recent moves `c5f2 g3f4 f8f4 f1f2 a8f8 h1g1 g4g7 a1f1 g7g3 c2d1 f4g4 f3h2`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rxf2 | 0.911 | 0.439 | 0.593 | 0.040 | 0.482 | 0.607 | 0.607 | 1 |
| Rgf4 | 0.089 | 0.334 | 0.248 | 0.021 | 0.316 | 0.377 | 0.377 | 0 |
| Rff4 | 0.000 | 0.140 | 0.081 | 0.031 | 0.151 | 0.015 | 0.015 | -2 |
| Qe3 | 0.000 | 0.031 | 0.022 | 0.006 | 0.033 | 0.000 | 0.000 | -5 |
| Rh4 | 0.000 | 0.014 | 0.011 | 0.012 | 0.018 | 0.000 | 0.000 | -5 |

...Rg4 was met by Nh2. ...Rxf2 can cash in pressure now. ...Rgf4 retreats to the same file and the attack eventually runs out. Even the favored capture has a poor value forecast.

## v24 game 5 · A knight changes direction

Played **23.Nc3** with 42.913 seconds on the pre-move clock.

FEN `r1r2bk1/1b3ppp/pq1p4/4pP2/4P3/1P3B2/2P1N1PP/R3QR1K w - - 5 23`

Recent moves `a5b6 d7b6 f4f5 e6e5 d4b6 c7b6 b2b3 b6d4 d2e1 c6b7 c3e2 d4b6`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qd2 | 0.000 | 0.318 | 0.275 | 0.447 | 0.313 | 0.329 | 0.329 | 0 |
| Nc3 | 0.000 | 0.275 | 0.243 | 0.465 | 0.204 | 0.233 | 0.233 | 0 |
| Qd1 | 0.000 | 0.134 | 0.131 | 0.471 | 0.176 | 0.173 | 0.173 | 0 |
| Ra2 | 0.000 | 0.082 | 0.086 | 0.427 | 0.123 | 0.107 | 0.107 | 0 |
| c4 | 0.019 | 0.064 | 0.078 | 0.421 | 0.107 | 0.092 | 0.092 | -1 |
| Rc1 | 0.000 | 0.040 | 0.046 | 0.450 | 0.077 | 0.065 | 0.065 | 0 |

After Ne2 forced the queen to b6, Qd2 develops the queen while retaining the knight on e2. Nc3 returns immediately and permits ...Rc7 and ...Qd4 again. A candidate survived despite the return penalty.

## v24 game 6 · Another rook detour

Played **12...Re8** with 54.681 seconds on the pre-move clock.

FEN `r1br2k1/1pq1bppp/p1nppn2/P7/4P3/1NN1B3/1PP1BPPP/R2Q1R1K b - - 2 12`

Recent moves `e7e6 a2a4 f8e7 e1g1 e8g8 g1h1 b8c6 d4b3 d8c7 a4a5 f8d8 c1e3`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Nd7 | 0.032 | 0.480 | 0.415 | 0.368 | 0.435 | 0.487 | 0.487 | 0 |
| Re8 | 0.000 | 0.216 | 0.173 | 0.332 | 0.228 | 0.219 | 0.219 | 0 |
| d5 | 0.098 | 0.105 | 0.138 | 0.296 | 0.153 | 0.132 | 0.132 | 0 |
| Bd7 | 0.150 | 0.039 | 0.066 | 0.284 | 0.071 | 0.058 | 0.058 | 0 |
| Qb8 | 0.000 | 0.066 | 0.062 | 0.315 | 0.087 | 0.077 | 0.077 | 0 |
| Rf8 | 0.000 | 0.032 | 0.033 | 0.324 | 0.025 | 0.026 | 0.026 | 0 |

...Nd7 is a plausible way to start queenside play. ...Rd8 followed by ...Re8 with the same rook uses two tempi. Black later converted anyway.

## v24 game 6 · An active interception

Played **57...Ra6** with 12.389 seconds on the pre-move clock.

FEN `8/P5p1/4r1k1/1p6/8/5K2/8/8 b - - 0 57`

Recent moves `f8f2 e5e6 f2g2 g4f3 g2b2 e4e5 b2b5 e5b5 a6b5 a5a6 e7e6 a6a7`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Ra6 | 0.663 | 0.793 | 0.839 | 1.000 | 0.894 | 0.873 | 0.873 | 0 |
| Re8 | 0.000 | 0.138 | 0.075 | 0.999 | 0.058 | 0.075 | 0.075 | 0 |
| Rf6+ | 0.337 | 0.057 | 0.071 | 0.995 | 0.048 | 0.052 | 0.052 | 0 |
| Kf6 | 0.000 | 0.001 | 0.001 | 0.547 | 0.000 | 0.000 | 0.000 | -8 |
| Rb6 | 0.000 | 0.001 | 0.001 | 0.382 | 0.000 | 0.000 | 0.000 | -8 |

...Ra6 follows ...Rxe6 and gets behind the a-pawn in time for ...Rxa7. A check from f6 would leave the threat unresolved.

## v24 game 7 · Queen stops the race

Played **41.Qg2** with 26.12 seconds on the pre-move clock.

FEN `Q7/2K1n3/3p1p2/2p5/7P/2P5/2Pkp3/8 w - - 1 41`

Recent moves `a2a4 e7e5 a4a5 f5e7 a5a6 e5e4 b6c7 e4e3 a6a7 e3e2 a7a8q e1d2`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qg2 | 0.985 | 0.605 | 0.744 | 0.479 | 0.819 | 0.942 | 1.000 | 0 |
| Qe4 | 0.001 | 0.144 | 0.077 | 0.506 | 0.166 | 0.039 | 0.000 | -7 |
| Kxd6 | 0.012 | 0.089 | 0.055 | 0.387 | 0.016 | 0.019 | 0.000 | -7 |
| Qf3 | 0.000 | 0.032 | 0.021 | 0.361 | 0.000 | 0.000 | 0.000 | -7 |
| h5 | 0.000 | 0.026 | 0.017 | 0.359 | 0.000 | 0.000 | 0.000 | -7 |

Qg2 takes control of e2 via the second rank. After ...Nd5+ Qxd5+ the promoted queen eventually takes e2. The recorded move is the only one with final mass.

## v24 game 11 · The long way around

Played **58.Rd7** with 12.188 seconds on the pre-move clock.

FEN `7k/5R1P/8/2p2p2/2P2Pb1/3Bb1P1/6K1/8 w - - 3 58`

Recent moves `h5h6 f3g4 h2g2 f2d4 h7g7 f6f5 g7c7 f8g8 h6h7 g8h8 c7f7 d4e3`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Bxf5 | 0.489 | 0.688 | 0.742 | 0.997 | 0.750 | 0.773 | 0.773 | 1 |
| Rxf5 | 0.007 | 0.179 | 0.108 | 0.986 | 0.111 | 0.110 | 0.110 | -1 |
| Re7 | 0.176 | 0.048 | 0.056 | 0.993 | 0.074 | 0.060 | 0.060 | 0 |
| Rf8+ | 0.223 | 0.024 | 0.033 | 0.994 | 0.043 | 0.042 | 0.042 | 0 |
| Rd7 | 0.025 | 0.014 | 0.013 | 0.996 | 0.023 | 0.015 | 0.015 | 0 |

Bxf5 would remove the last mobile kingside pawn immediately. The low-probability Rd7 was selected instead. The h-pawn fell, and White needed a second race.

## v24 game 13 · Knight coordination

Played **14.Nd2** with 52.79 seconds on the pre-move clock.

FEN `r2qrbk1/ppp2pp1/1n5p/4pb2/3nN3/P1NPB1P1/1P2PPBP/2RQ1RK1 w - - 2 14`

Recent moves `d2d3 f8e7 c1e3 e8g8 a2a3 f8e8 a1c1 e7f8 f3g5 h7h6 g5e4 c6d4`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| b4 | 0.090 | 0.328 | 0.292 | 0.441 | 0.322 | 0.321 | 0.252 | 0 |
| f4 | 0.185 | 0.267 | 0.292 | 0.526 | 0.316 | 0.352 | 0.491 | 0 |
| Bxd4 | 0.292 | 0.080 | 0.117 | 0.354 | 0.052 | 0.052 | 0.040 | 0 |
| Nd2 | 0.000 | 0.116 | 0.082 | 0.440 | 0.138 | 0.126 | 0.099 | 0 |
| h3 | 0.042 | 0.064 | 0.062 | 0.442 | 0.099 | 0.086 | 0.067 | 0 |
| Bd2 | 0.000 | 0.057 | 0.044 | 0.425 | 0.074 | 0.064 | 0.050 | 0 |

Consider f4 to press e5. White chose Nd2 and soon returned a knight to f3. Both knights can reach e4, so the SAN sequence by itself is weak evidence of a single wandering knight.

## v24 game 16 · A material concession

Played **20...Bh3** with 45.941 seconds on the pre-move clock.

FEN `r3r1k1/5ppp/1pB5/4P3/5Pb1/6P1/P6P/2R2RK1 b - - 0 20`

Recent moves `d8d1 a1d1 b7c6 f2f4 e5c7 e4e5 c8g4 d1c1 c7b6 e3b6 a7b6 g2c6`

| Candidate | Quick | Position | Prior | Value | After exchanges | After plans | Final | Material |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Bh3 | 0.256 | 0.206 | 0.235 | 0.079 | 0.311 | 0.307 | 0.307 | 0 |
| Rxa2 | 0.369 | 0.180 | 0.232 | 0.020 | 0.163 | 0.195 | 0.195 | -4 |
| Rec8 | 0.043 | 0.118 | 0.097 | 0.063 | 0.183 | 0.185 | 0.185 | -2 |
| Red8 | 0.071 | 0.083 | 0.078 | 0.041 | 0.145 | 0.133 | 0.133 | -2 |
| h5 | 0.000 | 0.076 | 0.053 | 0.045 | 0.123 | 0.112 | 0.112 | -2 |
| g6 | 0.000 | 0.045 | 0.034 | 0.052 | 0.075 | 0.069 | 0.069 | -2 |

After Bxc6 the bishop attacks the rook on e8. ...Rec8 would at least attack the bishop, though the short material review also dislikes it. ...Bh3 Bxe8 Rxe8 concedes the exchange without enough compensation. The wider shortlist did not solve this.
