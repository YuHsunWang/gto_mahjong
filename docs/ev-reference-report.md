# EV reference report

Run from the working tree based on `7f338e4`.

```bash
python scripts/ev_reference_report.py --sims 24
```

## Exact small walls

- Both sides use the same four closed hands, acting and next seats, dealer streak,
  live wall and 3-1 scheme. The opening discard has no last-draw bonus.
- Default rules pay the nearest winner. All pays both claimants on the same 6z.
- Both sides take wins and otherwise minimize shanten, then maximize improving
  copies left in the wall, then choose the lowest tile index. No calls or calibration.
- Every legal discard uses the push policy. The separate fold policy is excluded.
- For at most four tiles the engine cycles through physical permutations.
  One pass costs 1 trial for zero or one tile and 24 for these four-tile walls.
  Two copies each of 2p and 5p give six orders, each visited four times.

Draw has only 7m left. Nearest and All start with an empty wall.
Dealer acts at seat 0. In Streak, seat 1 acts and the dealer has two repeats.
After Dealer discards 2p, seat 3 deals in for 7 in three of the six orders.
The other three end in a draw.

Payments are signed and ordered by seat 0 through 3. Difference is the largest
absolute error across the four means and the actor's signed EV. Pass requires
at most 1e-9. The tests also score these hands independently.

| Case | Discard | Exact payments | Engine payments | Difference | Pass |
|---|---|---|---|---:|---|
| Draw | 1z | (-7, 0, 0, 7) | (-7, 0, 0, 7) | 0 | yes |
| Draw | 14 others | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 | yes |
| Nearest | 1z | (-7, 0, 0, 7) | (-7, 0, 0, 7) | 0 | yes |
| Nearest | 6z | (-7, 7, 0, 0) | (-7, 7, 0, 0) | 0 | yes |
| Nearest | 13 others | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 | yes |
| All | 1z | (-7, 0, 0, 7) | (-7, 0, 0, 7) | 0 | yes |
| All | 6z | (-14, 7, 7, 0) | (-14, 7, 7, 0) | 0 | yes |
| All | 13 others | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 | yes |
| Dealer | 1m | (24, -8, -8, -8) | (24, -8, -8, -8) | 0 | yes |
| Dealer | 2p | (7/2, 0, 0, -7/2) | (3.5, 0, 0, -3.5) | 0 | yes |
| Dealer | 13 others | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 | yes |
| Streak | 1m | (-12, 26, -7, -7) | (-12, 26, -7, -7) | 0 | yes |
| Streak | 2p | (0, 3, 0, -3) | (0, 3, 0, -3) | 0 | yes |
| Streak | 13 others | (0, 0, 0, 0) | (0, 0, 0, 0) | 0 | yes |

## Calibrated deal-in paths

Injected hands bypass calibration. These checks say nothing about the
accuracy of fitted probabilities or the production opponent policy.

| Path | Status |
|---|---|
| Opening discard and later discards with fitted ron probabilities | Not verified |
| Nearer claims before an actor win and residual play after no claim | Not verified |
| Opponent payment from a sampled winning hand or a fixed value | Not verified |
| Robbing an added kong | Not verified |

## MJ-006 corpus gate

At 24 trials per discard, 26 cases cover 336 comparisons.
This gate uses tolerances and shared settlement. A partial permutation cycle
can give some orders more weight. The budget above only controls the corpus
and pruning measurements.

| Mean absolute EV error | Top-1 agreement | Ranking pairs | Inversion rate | Mean regret | Max regret | Kendall tau-b | Gate |
|---:|---:|---:|---:|---:|---:|---:|---|
| 0 | 100.00% | 674 | 0.00% | 0 | 0 | 1 | pass |

## MJ-008 pruning

Recall against exhaustive ranking at the same budget over 6 seeded cases.
The target is 99% at 200 trials, the budget grading uses. At 24 trials
the ranking compared against is mostly noise, so a low recall there says little.
Neither row establishes exact mid-game EV; `docs/screen-survivors.md` has the
larger measurement. Use `--json` for case results and timings.

| Trials | Selector | Recall@1 | Mean regret | Worst regret |
|---:|---|---:|---:|---:|
| 24 | Fixed top-k | 100.00% | 0 | 0 |
| 24 | Confidence screening | 16.67% | 2.15972 | 7.95833 |
| 200 | Fixed top-k | 83.33% | 0.174167 | 1.045 |
| 200 | Confidence screening | 100.00% | 0 | 0 |
