# Discard screening and ranking loss (#144)

Frozen before any held-out evaluation. The unit is the acting seat's expected
net payment under the model. Results apply to these positions and selector
seeds only. [PR #177 for #143](https://github.com/YuHsunWang/gto_mahjong/pull/177)
compares four-seat payments for every legal discard on five small walls
(draw, deal-in, double ron, dealer self-draw, self-draw against a dealer streak)
with enumeration, independent scoring and hand calculations. That scope
excludes calibrated production sampling and human performance.

## Inputs

Engine and benchmark_corpus() at e1f6e4d7427ec662584019555abc10a13b1883e8.
The script checks the SHA-256 of concatenated Python sources in sorted path
order under taimahjong and the server CalibrationProvider ID for calibration.json
plus opponent-shanten.json in data/
`sha256:cbf317b58534f75f9c751e65f7197c6dc9c69e2c44694c03052a4247817339da`.
Use DEFAULT_RULES (taiwanese-nearest-v1), production discard policy at every
seat, closed actor, default context and seat inference. Each held-out case
replaces only the actor hand in its paired development fixture, preserving
opponent views, visible counts, horizon and scheme. No generation or filtering
by EV. These matched cases share public situations.

| i | Development fixture | Turns | Scheme | Held-out hand (i + 6) | Timing seconds |
|---|---|---:|---|---|---:|
|0|early-default|12|3/1|123456m34567p234789s|3.443|
|1|mid-declared|6|3/1|23456789m234p34566s1z|1.113|
|2|late-pressure|2|5/2|11234m456p678s112233z|0.760|
|3|flush-hand|6|5/2|11223344556678899p|1.611|
|4|dealer-streak|4|3/1|123789m22456p34567s5z|2.079|
|5|open-flush-opponent|3|5/2|345678m67889p123s777z|2.265|

## Budget and procedure

Development timing first, one serial process, one exhaustive call per case,
24 trials, seeds 144000+i. Total 11.272 s. To target about half an hour per
split, allocate two full cycles of the 800 hidden hands per exhaustive batch.
Linear projection for two such calls plus selection at full-candidate cost
is 11.272 × (3200 + 400 + 24) / 24 ≈ 28 minutes per split. This extrapolates
development costs to held-out hands. Cache reuse, candidate counts and hand
complexity can change runtime substantially. The timing above ran beside two
other heavy jobs; a re-run alone on the same machine took 5.760 s in total,
so a split may finish in about half the projection. The budget stays as frozen.

1. For index j = 0…11 in split order, select with ev_rank defaults (analysis
   budget 400, top_k 5, extra defensive opening allowed), seed 146000+j.
   The separate 24-trial pilot uses that seed XOR 0x9E3779B97F4A7C15.
   Exclude the fold policy row throughout. Break EV ties by lower tile ID.
2. Run ev_rank(exhaustive=True) at 1600, seed 146100+j. Freeze reference
   leader A, highest reference survivor B and selection winner C. Report
   fractions retained among reference top 1/3/5 and all tiles within 0.10
   inclusive of A. This predeclared material margin matches the engine's
   SCREENING_EFFECT_MARGIN in payment units. Reference ranks are noisy.
3. Run ev_rank(exhaustive=True) at 1600, seed 146200+j. Report signed
   confirmation gaps A−B (screen), B−C (ranking), A−C (total), including
   reversals. Each call shares trial worlds across candidates. Pair trial
   payments before using ClusteredSampleMoments by hidden stratum. Individual
   approximate normal 95% intervals condition on the nominations. A gap
   wholly above 0.10 is material, below −0.10 reversed, strictly inside
   ±0.10 small, otherwise unresolved. Identical tiles have zero pair gap.
4. To account for possible nomination errors, also form approximate 95%
   simultaneous confirmation intervals per case using Bonferroni over all
   unordered tile pairs. A distinct pair with missing or zero SE gets
   unbounded limits. For sets X,Y take max over x in X of min over y in Y
   of each endpoint for x−y. This bounds max EV(X) − max EV(Y). Compare
   all vs kept, kept vs {C}, all vs {C}. Set inclusion gives a zero floor
   on these loss bounds. Mark each loss material if its
   lower bound exceeds 0.10, small if its upper bound is below 0.10, else
   unresolved. No cross-case coverage claim. Never extend or retry for a
   favorable result.

## Run from the repository root

```sh
export PYTHONPATH=.
P=/home/yu_hsun/code/mahjong/.venv/bin/python
$P scripts/measure_screening_loss.py timing /tmp/ev144
$P scripts/measure_screening_loss.py smoke /tmp/ev144
$P scripts/measure_screening_loss.py development /tmp/ev144
$P scripts/measure_screening_loss.py held-out /tmp/ev144
```

Smoke uses development case 0 only, four trials per phase and seeds
145000/145100/145200. It checks plumbing only. Keep the same directory
and repeat the interrupted command to resume from the last atomic phase
checkpoint. Each mode writes its own JSON (including ordered tile IDs and
EVs, seeds and elapsed seconds) and Markdown summary. Preserve both files.
