# Tal v11 paired style diagnosis

Development positions only. Each policy is compared with Tal in exactly the same positions.

| Metric | Actual Tal | v10 | v11 | v11 classical input |
|---|---:|---:|---:|---:|
| quiet | 50.00% | 55.00% | 53.33% | 55.00% |
| check | 26.67% | 21.67% | 25.00% | 23.33% |
| capture | 28.33% | 23.33% | 21.67% | 21.67% |
| quiet_pressure_gain_ge2 | 5.00% | 3.33% | 3.33% | 3.33% |
| geometric_material_offer | 25.00% | 33.33% | 33.33% | 31.67% |
| same_piece_followup | 25.00% | 23.33% | 26.67% | 25.00% |
| immediate_own_move_reversal | 3.33% | 3.33% | 5.00% | 3.33% |
| piece_pawn | 20.00% | 25.00% | 23.33% | 25.00% |
| piece_knight | 18.33% | 20.00% | 18.33% | 16.67% |
| piece_bishop | 18.33% | 18.33% | 21.67% | 18.33% |
| piece_rook | 13.33% | 13.33% | 13.33% | 15.00% |
| piece_queen | 18.33% | 13.33% | 13.33% | 15.00% |
| piece_king | 11.67% | 10.00% | 10.00% | 10.00% |

## Candidate coverage

- v11: 5/21 misses with completed search scores had Tal's actual move outside the scored roots.
- v11_classical_input: 5/20 misses with completed search scores had Tal's actual move outside the scored roots.

This supports examining the Tal-trained prior and candidate coverage. It does not justify choosing arbitrary alternatives, always widening search, or adding sacrifice bonuses.
The next learning experiment already uses real Tal sequences; it must demonstrate held-out gains before integration.
Phase-specific rates, game-level uncertainty, and source hashes are in style-diagnostics.json.
This diagnosis establishes neither an improvement nor platform undetectability.
