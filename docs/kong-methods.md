# Pricing the replacement draw

**Yes, roughly.** In play, an open kong is like a pon plus drawing a tile. You commit another tile and shorten the live wall. Before you commit, you don't know what you'll draw. That tile could win immediately or change which discard is best. A pon needs one discard ranking. The trainer repeats that work for every possible replacement, averaging by unseen copies. Even its faster open-kong path spent 6,523 of 9,693 rollouts choosing discards. Each ranking screens candidates and also simulates folding.

**Try D for fast estimates.** Keep the trainer's replacement generator, immediate payments and wall adjustment. Allocate about 1,000 trials across tile kinds in proportion to copies. For each nonwinner choose the discard minimizing shanten, breaking ties by most improving copies, then tile order. Batch each kind on its own seed. Combine means with exact copy weights and variances of means with squared weights. This would change the estimator and its uncertainty calculation. No product or grading change here.

## Comparison

I split the 43 offers by game. On 7 exploration offers D used 13.21 CPU seconds against A's 64.74 at similar standard error (0.183 versus 0.189). I chose D before testing the remaining 36. Points use base 3 plus 1 per tai. The supplied reference uses 100 pick trials, 600 valuation trials per kind and 6,000 for alternatives. It has sampling and discard error too.

A uses 12 pick trials and 100 valuation trials per kind, sharing valuation worlds across kinds. B draws replacements independently by copies, batching identical draws with D's discard rule. C uses D's allocation but runs A's picker when shanten falls or acceptance widens. Other draws still get sampled. C is unbiased for that hybrid policy conditional on its picks, with no guarantee against the reference. E uses D's allocation with A's picker everywhere. All simulated picks use separate randomness from valuation.

Held-out means per kong follow. CPU includes children. Wall seconds with 8 workers are indicative on this shared machine. SE is root mean square conditional standard error. RMSE and signed error compare kong values to reference. Matched rolls project equal SE to A by scaling valuation counts by the ratio of mean squared SEs, keeping pick costs fixed. This assumes inverse sample-size variance. Other columns are measured.

| Method | Rolls | Matched rolls | CPU s | Wall s | SE | RMSE | Signed | Settled | Wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A current | 9,693 | 9,693 | 64.61 | 9.43 | .168 | .272 | −.195 | 18 | 0 |
| B random | 994 | 925 | 13.36 | 2.05 | .162 | .214 | +.041 | 15 | 0 |
| C selective | 4,159 | 3,996 | 28.01 | 4.19 | .154 | .178 | −.053 | 15 | 0 |
| D stratified | 997 | 875 | 13.25 | 2.05 | .157 | .172 | +.047 | 12 | 0 |
| E simulated | 7,520 | 7,314 | 37.36 | 5.60 | .1495 | .243 | −.146 | 18 | 0 |

D saved CPU by a factor of 4.88, or 1.79 including shared alternatives (51.55 CPU seconds, 24 pick and 2,000 value trials). D averaged .193 points above E. No average loss appeared against short simulated picks. Ignoring danger and hand value could still hurt individual decisions.

Settled means the gap to the best alternative exceeded 2.576 combined unpaired SEs in magnitude. Wrong means opposite to the reference mean gap. Every settlement rejected the kong. Only 2 reference means favored it, neither clearly. A's negative error may help it reject more often. **These data cannot establish sensitivity to good open kongs.** SE excludes picker variability and follows trainer conventions despite hidden-world reuse and selection among alternatives.

Trial SD was 5.96 for passing and 1.68 for A across 31.83 kinds. B's variance was 26.21, giving an estimated 3.43-fold valuation-only rollout advantage at equal variance, including the policy difference.

All 700 exploration trial values matched `_open_kong_trials` exactly. Despite changed draw order, matching seeds and counts (100 each) gave paired gap variance divided by independent variance of .943 against pass and .870 against pon, pooling across offers. The sampler reshuffles with budget. I did not test pairing at unequal budgets or with D.

## Own draws

On 2 concealed and 2 added offers I recreated the trainer's kong calculation with independent 200-trial picking and valuation. Both methods shared a decline estimate and fixed robbery estimates from `robbed_kong_risk` (probabilities .030 and .085). Add unconditional payment to survival probability times continuation value.

Against that baseline D had .080 RMSE and −.067 signed error. Conditional SE rose from .1175 to .142. Kong-only cost fell from 46,222 to 961 rollouts (1,410 projected at equal SE), 173.80 to 8.67 CPU seconds and 25.55 to 1.33 wall seconds. Both settled 3 offers including 2 favorable, with no disagreement on settled signs. This diagnostic excludes robbery uncertainty. I did not measure repeat-seed reliability, later kongs or live player outcomes.

Run `PYTHONPATH=. python scripts/kong_methods.py summary` to summarize saved batches.
