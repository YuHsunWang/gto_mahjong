"""Print the exact payment checks and the MJ-006 and MJ-008 measurements."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from taimahjong.ev_benchmark import measure_pruning
from taimahjong.quiz import REFINE_SIMS
from taimahjong.reference_ev import (
    compare_reference_corpus,
    compare_small_wall,
    corpus_gate,
    representative_reference_cases,
    small_wall_cases,
)
from taimahjong.tiles import SUITS


def print_payments() -> None:
    print("""## Exact small walls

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
|---|---|---|---|---:|---|""")
    for case, rules in small_wall_cases():
        rows = compare_small_wall(case, rules)
        # A zero payment can still hide a wrong actor EV, so only rows that pass
        # are folded into the summary line.
        shown = [row for row in rows if any(row.exact) or any(row.engine) or row.difference > 1e-9]
        rest = [row for row in rows if row not in shown]
        for row in shown:
            tile = row.evaluation.discard
            label = f"{tile % 9 + 1}{SUITS[tile // 9]}"
            exact = ", ".join(map(str, row.exact))
            engine = ", ".join(f"{x:g}" for x in row.engine)
            passed = "yes" if row.difference <= 1e-9 else "no"
            print(f"| {case.name} | {label} | ({exact}) | ({engine}) "
                  f"| {row.difference:g} | {passed} |")
        if rest:
            worst = max(row.difference for row in rest)
            print(f"| {case.name} | {len(rest)} others | (0, 0, 0, 0) | (0, 0, 0, 0) | {worst:g} | yes |")
    print("""
## Calibrated deal-in paths

Injected hands bypass calibration. These checks say nothing about the
accuracy of fitted probabilities or the production opponent policy.

| Path | Status |
|---|---|
| Opening discard and later discards with fitted ron probabilities | Not verified |
| Nearer claims before an actor win and residual play after no claim | Not verified |
| Opponent payment from a sampled winning hand or a fixed value | Not verified |
| Robbing an added kong | Not verified |""")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sims", type=int, default=24)
    parser.add_argument("--json", action="store_true", help="print the original benchmark JSON")
    args = parser.parse_args()
    corpus = compare_reference_corpus(representative_reference_cases(), sims=args.sims)
    pruning = measure_pruning(sims=args.sims)
    if args.json:
        print(json.dumps({
            "oracle_comparison": asdict(corpus),
            "pruning": asdict(pruning),
        }, indent=2))
        return

    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    print(f"""# EV reference report

Run from the working tree based on `{commit}`.

```bash
python scripts/ev_reference_report.py --sims {args.sims}
```

""", end="")
    print_payments()
    print(f"""
## MJ-006 corpus gate

At {args.sims} trials per discard, {corpus.cases} cases cover {corpus.candidate_comparisons} comparisons.
This gate uses tolerances and shared settlement. A partial permutation cycle
can give some orders more weight. The budget above only controls the corpus
and pruning measurements.

| Mean absolute EV error | Top-1 agreement | Ranking pairs | Inversion rate | Mean regret | Max regret | Kendall tau-b | Gate |
|---:|---:|---:|---:|---:|---:|---:|---|
| {corpus.mean_absolute_ev_error:.10g} | {corpus.top1_agreement:.2%} | {corpus.ranking_pairs} | {corpus.ranking_inversion_rate:.2%} | {corpus.mean_top1_regret:g} | {corpus.max_top1_regret:g} | {corpus.rank_correlation:.10g} | {"pass" if corpus_gate(corpus).passed else "fail"} |

## MJ-008 pruning

Recall against exhaustive ranking at the same budget over {pruning.cases} seeded cases.
The target is {pruning.target_recall:.0%} at {REFINE_SIMS} trials, the budget grading uses. At {args.sims} trials
the ranking compared against is mostly noise, so a low recall there says little.
Neither row establishes exact mid-game EV; `docs/screen-survivors.md` has the
larger measurement. Use `--json` for case results and timings.

| Trials | Selector | Recall@1 | Mean regret | Worst regret |
|---:|---|---:|---:|---:|""")
    for sims, report in ((args.sims, pruning), (REFINE_SIMS, measure_pruning(sims=REFINE_SIMS))):
        print(f"| {sims} | Fixed top-k | {report.fixed_top_k_recall_at_1:.2%} "
              f"| {report.fixed_top_k_mean_regret:g} | {report.fixed_top_k_worst_regret:g} |")
        print(f"| {sims} | Confidence screening | {report.recall_at_1:.2%} "
              f"| {report.mean_regret:g} | {report.worst_regret:g} |")


if __name__ == "__main__":
    main()
