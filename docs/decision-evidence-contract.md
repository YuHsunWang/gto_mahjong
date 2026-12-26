# #142 — first local slice: decision-evidence contract corpus

Base: `78c8b2a071077546865d0658ab568cf6e9b57ff0` (the existing #139/#141 work).
This is a **fixture/contract-first slice**, not completion of #142 and not a
new evidence API. Production engine, API, UI, EV, rollout, and simulator code
are unchanged.

## Frozen inputs and labels

`tests/fixtures/decision_evidence_v1.json` contains 12 distinct legal pending
decisions: eight development cases (`D01`–`D08`) and four evaluation cases
(`E01`–`E04`). Each specifies the rules version, absolute observing/opponent
seats, decision cutoff, candidate held in the observing hand, declaration
ordinal, expected per-opponent status, and source provenance where available.
The entire fixture (including labels) is pinned by SHA-256 in the test:

```
7901ffff67327a1a269ec5b02f51b662ecad12343797fdf1ba6010a9253cd844
```

These are hand-labelled **synthetic contracts**, not human replay validation,
calibration, or a held-out performance estimate. Evaluation labels are frozen
and mechanically audited by the same tests, not represented as blind testing.
Ten distinct initial deals were selected for the specified legal declaration
path, plus one call-containing deal used at two different cutoffs. Selection
was based on legality/path coverage, not accuracy of an evidence classifier.
No production evidence classifier was fitted or changed.

Before the final freeze, an E03 inventory authoring mistake was corrected:
although its queried 9m has no declaration evidence, the hand still retains
2m/3m in the declared-seat intersection. Its full inventory is therefore
`[1, 2]`, not `[]`. The corpus was also expanded from shared decision variants
to 12 distinct `(initial deal, decision cutoff)` pairs before final freeze.
Do not regenerate labels from production output or present these consistency
checks as an independent effectiveness evaluation.

### Replay and cutoff convention

Each replay stores all four physical starting hands (dealer has 17 tiles at
its pending first discard), ordered live wall, retained dead wall, and fixed
scripted discard policy. No original checkout or runtime data catalog is used.
Run the real `play_game(initial_state=..., state_hook=..., discard_policy=...)`;
the test never changes the simulator or mutates state-hook inputs. The fixed
policy discards the draw (or the lowest held tile after a call), except seat
1's second discard is 9m. Declared seats remain under the engine's forced
tsumogiri rule. Engine logic determines declarations, calls, ron and tsumo.

`as_of.after_discards = N` means **before** the next pending discard, after
exactly N discards have completed, including any intervening draw/call.
`as_of.pending_seat` disambiguates the observer. Source `discard_event` is the
one-based ordinal in that replay; `discard_number` is the source seat's stable
one-based discard ordinal; `river_index` is a zero-based slot in the retained
river at the cutoff. **These test ordinals are not existing production event
IDs.** The declaration is anchored at its discard event and excluded from
strictly-post-declaration evidence.

Tests replay both to the exact cutoff and to a longer 16-discard history,
compare the retained observation and transcript prefix, assert tile
conservation (all four copies of each of 34 types), hand/set sizes, actual
migi tenpai, candidate ownership, and provenance. A separate leakage trap
shows that seat 1's later matching 3m really does change `declared_safe` if a
future view is accidentally substituted.

## Expected per-opponent table

Tile IDs are zero-based (`0=1m`, `1=2m`, `2=3m`, `8=9m`, `26=9s`).
`E@k` means own strictly-post-declaration discard event k with exact source
fields in JSON; `N` means no declaration evidence, **not proven danger**;
`?` means the requested inference is indeterminate. Omitted seats are not in
that case's observed opponent scope, not silently safe.

| Case | Cutoff / observer | Candidate | Per-opponent result | Contract coverage |
|---|---|---|---|---|
| D01 | 8 / 0 | 0 | 1:N, 2:N, 3:N | Same tile before seat 1's declaration |
| D02 | 8 / 0 | 8 | 1:N, 2:N, 3:N | Declaration tile itself excluded |
| D03 | 12 / 0 | 1 | 1:E@10 | One observed opponent; post-declaration tsumogiri |
| D04 | 12 / 0 | 2 | 1:N, 2:E@7, 3:N | Seat 1's matching discard is only in the future |
| D05 | 4 / 0 | 0 | 1:N, 2:N, 3:N | Matching river tile but seat 1 undeclared |
| D06 | 12 / 0 | 1 | 1:E@10, 3:N | Mixed declared/undeclared observed seats |
| D07 | 8 / 0 | 2 | 1:N, 2:E@7 | Two declarations, only one with evidence |
| D08 | 11 / 3 | 26 | 0:N, 1:N, 2:N | Claimed tile in meld provenance, absent from source river |
| E01 | 16 / 0 | 1 | 1:E@10, 2:E@15, 3:N | Two declared-seat sources; held intersection retained |
| E02 | 16 / 0 | 1 | 1:?, 2:E@15, 3:N | Source-order observation unavailable for seat 1 |
| E03 | 16 / 0 | 8 | 1:?, 2:?, 3:N | Foreign discard does not prove passed-win safety |
| E04 | 12 / 0 | 8 | 1:N, 2:N, 3:N | Undeclared tedashi / possible changed wait |

The existing engine's `declared_safe` **modifier**, not numerical zero danger,
is checked against supported labels. Existing `ev_rank` and `/api/ev/rank`
retain the held-tile intersection across **observed declared** opponents only;
undeclared or omitted seats do not become table-wide evidence. API tests
verify inventory serialization from the already-truncated snapshot, not an
unimplemented per-opponent explanation response. There is no universal-safe
label.

## Explicit blockers — do not invent missing rules or history

1. `RiverEntry` has only tile/origin. `OpponentView` supplies a retained river,
   a river-slot declaration index, and aggregate discard count. It has no global
   event IDs, declaration event ID, source completeness flag, or pass history.
   A final view plus a global cutoff cannot reconstruct these reliably.
   E02 is an **abstention contract with an observation mask**, not a claim that
   the production API supports redaction or reports `indeterminate`. Its engine
   inventory comparison is deliberately excluded. Unsupported API fields are
   tested to return 422 rather than being silently ignored.
2. The simulator explicitly prohibits calls on a declared player's discard,
   because the retained river index anchors declaration/safety. D08 is a real
   **undeclared-source** claim, not an invented legal post-migi claim. Legal
   called-away *post-migi* evidence cannot be accepted under the present model
   without a rule/event-contract decision and simulator work outside this slice.
3. The engine automatically resolves valid ron; it has no legal `can_win/pass`
   branch. E03 contains a real foreign discard, but no assertion that someone
   actually could win and passed. It freezes the expected abstention for that
   unsupported inference. Likewise E04 covers an undeclared tedashi with a
   possible changed wait, not an invented declared-player wait change. Migi
   forces drawn-tile discards under the current project rules. #136's pass
   semantics are not solved here.
4. The stateless API accepts no global `as_of` or provenance-completeness
   fields and the analysis UI has no per-opponent event-evidence payload.
   A new wire/event contract is prerequisite to end-to-end acceptance. This
   slice does not bolt a guessed event model onto the engine/API/UI.

## Reproduce

Use the interpreter behind this environment's pytest executable; `python3`
points to a separate installation without pytest/dependencies.

```sh
cd <repository-worktree>
/usr/bin/python -m pytest -q tests/test_decision_evidence_contract.py
/usr/bin/python -m pytest -q tests/test_decision_evidence_contract.py tests/test_safe_inventory.py tests/test_meld_provenance.py tests/test_api.py tests/test_claims.py
node --test tests/test_analysis_ui.mjs
git diff --check
git diff --cached --check
```

Observed targeted Python regression run: **144 passed** (including **50** new
corpus/contract checks). Existing Node
analysis-page suite: **5 passed, 0 failed**. No slow suite or cross-harness was
run. The initial corpus-existence test was observed red before adding data.

Next implementation gate: agree a public, stable event identity/declaration
ordering and completeness contract; decide whether post-migi claims and
passed-win evidence are supported house rules. Then add failing API/UI
per-opponent/as-of tests against that agreed contract before production
implementation. Keep the frozen labels and legacy declared-intersection
semantics; do not modify EV, ranking, rollout budgets, or #136 to make the
fixtures appear supported.

## Follow-up local audit (2026-12-01; unstaged additions)

The staged corpus and its frozen SHA-256 are unchanged. Before editing, the
three existing files were stable across repeated reads; no worktree index lock
or process explicitly targeting this worktree was found. This is an observed
local check, not a claim of an exclusive cross-host lock.

The original `discard_sources` reconstructed the policy's intended choice.
Twelve additional audit checks now independently recover the *actual* discard
from consecutive real-engine hand deltas, cross-check engine event seat/turn,
retained river entries or exact called-away meld provenance, and compare the
whole recovered transcript with that helper. They also check label reasons for
before/at/future declaration matches and ensure evidence names the queried tile
and another absolute seat. The audit may inspect the longer replay to validate
fixture authorship; production evidence comparisons still use only the frozen
cutoff. No labels were generated or changed. A process-local corruption of the
helper's tile values was rejected by D03's audit; no repository file was mutated
for that negative control.

Actual follow-up commands/results (all from this worktree):

```sh
/usr/bin/python -m pytest -q tests/test_decision_evidence_contract.py -k observed_engine
# 12 passed, 50 deselected (5.01s)
/usr/bin/python -m pytest -q tests/test_decision_evidence_contract.py
# 62 passed (31.96s)
/usr/bin/python -m pytest -q -m 'not slow' tests/test_danger.py tests/test_opponent_state.py tests/test_concealed_kong_hidden.py
# 23 passed (21.63s)
/usr/bin/python -m pytest -q tests/test_api.py::test_quiz_grade_honors_the_scoring_scheme tests/test_api.py::test_trainer_session_flow_discard_scorecard_and_reload
# 2 passed (31.37s), isolated retry of earlier timeout cases
node --test tests/test_analysis_ui.mjs
# 5 passed, 0 failed
```

The original five-file regression command above passed **144 tests before the
audit addition (43.57s)**. After the addition, three combined runs each reported
**155 passed, 1 failed** due to the API module's existing 30-second timeout:
respectively `test_trainer_session_flow_discard_scorecard_and_reload`,
`test_quiz_grade_honors_the_scoring_scheme`, and
`test_trainer_payload_tells_player_when_hand_is_auto_locked`. The middle run
added `--timeout=120`, but the module-level `pytest.mark.timeout(30)` still
applied. Isolated retry passed the first two cases; the third was not retried.
These are real failed runs, not an all-green regression result. No timeout
markers, production code, EV/ranking, or simulation budgets were changed to
hide them. No slow suite, browser E2E, or cross-harness was run: the Node test
uses a dependency-free DOM stub, not the analysis screen in a real browser.

Acceptance remains **partial / blocked**, not issue completion: 12 synthetic
replays and supported legacy per-opponent modifiers/inventories are verified;
E02 source incompleteness and E03 passed-win labels remain desired abstentions,
not implemented production responses. Stable public event/declaration identity,
ordering/completeness, explicit project pass/call rules, and a per-opponent
API/UI contract are still prerequisites. No undocumented house rule is inferred.

## Minimal-interface source gate audit (2026-12-01)

**Blocked before production implementation.** The accepted minimal scope allows
only same-opponent retained, strictly-post-declaration public evidence at the
queried decision cutoff. It does not require resolving passed-win or post-migi
claim rules. Those broader rules are therefore not the reason this minimal
interface is blocked; the missing trusted decision-scoped source is.

The current production paths were inspected rather than treating the test-only
transcript as an available source:

- `server/api.py:817–849,867–982`: `/api/ev/rank` builds `OpponentView` solely
  from the client's river/declaration-slot/aggregate-count claims. Its opponent
  list has no absolute seat, trusted replay/session reference, event identity,
  declaration-event identity, global cutoff, or completeness metadata. An array
  position is not an authoritative opponent seat. New client-provided metadata
  would not make those observations authoritative.
- `taimahjong/selfplay.py:175–219,1012–1019,1051–1077`: `DecisionSnapshot`
  contains public retained rivers, but no ordered source transcript or event
  cutoff. `GameState` is explicitly a true-state checkpoint, not a policy/public
  observation. Its diagnostic event dictionaries contain seat/local turn and
  declaration status but omit the discarded tile and origin; they also contain
  hidden `true_tenpai`/`true_shanten` and model danger values. Passing these
  dictionaries to the API/UI would leak hidden information and still would not
  supply the required public tile-event contract.
- `taimahjong/quiz.py:169–225,331–384` and `server/api.py:200–244`: conversion
  to quiz positions retains rivers and per-seat counters, not a trusted ordered
  public event prefix or completeness marker. The seed alone is not an existing
  API contract identifying a captured public decision-event transcript.
- `taimahjong/trainer.py:1089–1114` and `server/api.py:545–557,584–653`: trainer
  yields the human decision's position, while actual discard transitions update
  `RiverEntry` and counters without retaining a public event transcript. Session
  `step` counts human decisions (including call/kong choices), not global discard
  events. It cannot be relabelled as the required observation cutoff.
- `server/static/js/tools.js:101–134` consumes the stateless ranking response;
  `trainer.js`'s browser/sessionStorage history contains selected human frames,
  not authoritative, complete opponent events. Neither is an event source.

Consequently no positive API/UI acceptance case can currently be grounded in a
supported trusted production source without extending the public observation
pipeline. Do not manufacture event IDs from final river slots, promote fixture
ordinals or client claims into authoritative evidence, infer evidence from EV
or danger zero, or ship an always-`無法判定` response as completion. The existing
12 replay fixtures and inventory/intersection semantics remain untouched.

No production code or new feature tests were written after this gate failed;
there is **no API/UI RED→GREEN implementation result**. A positive browser/API
joint E2E and the requested evidence negative/fallback matrix remain blocked,
not skipped successes. The Node tests below exercise DOM stubs only. To resume,
first authorize a narrowly scoped engine-owned public discard/declaration
projection captured at transition time, with a replay/session identity,
absolute seat, stable per-source identity/order, explicit decision cutoff and
completeness; then carry that trusted prefix into an existing decision path.
No broad event store or #136 pass/claim semantics are necessary for this retained
own-discard subset, but the source projection is not present in today's route.

Actual regression commands/results for this audit (existing tests, no fixture
regeneration, no timeout override, no slow suite or cross-harness):

```sh
/usr/bin/python -m pytest -q tests/test_decision_evidence_contract.py tests/test_safe_inventory.py tests/test_meld_provenance.py tests/test_claims.py
# 101 passed in 11.02s
/usr/bin/python -m pytest -q tests/test_api.py
# 55 passed in 66.15s (0:01:06)
node --test tests/test_analysis_ui.mjs
# 5 passed, 0 failed, 0 skipped; duration_ms 662.952441
git diff --check
# exit 0
git diff --cached --check
# exit 0
```

This isolated API run passed; it does not erase the earlier combined-run
30-second timeout failures recorded above. The Git index and staged blob IDs
are preserved; only this appended audit is an additional unstaged change.

## Authorized trainer-only public projection (2026-12-02)

The user subsequently authorized the narrow engine-owned source described above.
The earlier blocked audit and its timeout record remain historical evidence;
this additive implementation does not retroactively turn those runs into passes.

### Implemented scope and trust boundary

- `play_trainer` owns a new per-hand random `scope`; actual discard transitions
  allocate monotonic `event_id` values. A discard event includes absolute seat,
  public tile/origin, the seat's actual discard number, public declaration state,
  and whether the discard remains in its owner's river. The first declared
  discard is the declaration event (the same event is **not** strictly later).
- Actual human/bot claims mark the just-discarded event non-retained. Immutable
  prefixes are captured at every discard/call/kong decision yield. Neither a
  human-decision `step`, final river slot, client assertion, wall/clock timestamp,
  nor the diagnostic selfplay event dictionaries are used as source identity.
  `cutoff` is the last captured public discard event at that actual decision;
  this is a narrow discard/declaration projection, not an all-action replay log.
- Existing trainer new/act/get responses add `decision.public_evidence` only.
  The source is a typed server-owned generator snapshot, never an ingestible
  client payload. Unknown source fields in requests still return HTTP 422.
  Quiz/manual/stateless rank routes and all existing EV/order/budget logic are
  unchanged. No generic safety inference or pass/post-declaration-call rule is
  introduced; #136/#143/#147 and cross-harness work remain outside this slice.
- The projector checks complete contiguous prefix/cutoff, absolute seat and
  per-seat discard chronology, origin, retained-river alignment, and declaration
  alignment. Each held candidate is projected independently against each
  opponent. A positive row requires that same opponent's retained same-tile
  discard with `declaration_event_id < discard_event_id <= cutoff`, and carries
  scope/seat/tile/origin/discard-number/declaration/discard/cutoff provenance.
  Missing, legacy, incomplete, inconsistent or untyped sources abstain. A complete
  source without matching proof also says `indeterminate`, **not** unsafe/zero
  danger/safe against everyone.
- Trainer's existing review rail adds a collapsed **逐家公開證據** section.
  Positive copy is **報聽後本人牌河證據**; all other candidate/opponent pairs show
  **無法判定**. The note explicitly limits this to that opponent, and frozen
  feedback uses the frozen decision, not the next session's evidence. Old browser
  history without the additive field also abstains.

### Actual RED → GREEN and regression output

```sh
/usr/bin/python -m pytest -q tests/test_trainer_evidence.py
# initial RED: 3 failed in 25.88s (absent source field/capture)
# corrected spoof expectation: request rejects unknown field with 422;
# rerun source test RED: 1 failed in 2.38s (public_evidence absent)
# source capture GREEN: 3 passed in 3.26s
/usr/bin/python -m pytest -q tests/test_trainer_evidence.py -k 'exact_event or act_and_resume'
# semantic/API RED: 2 failed, 3 deselected in 51.76s
# (expected real positive was indeterminate before projector implementation)
/usr/bin/python -m pytest -q tests/test_trainer_evidence.py
# semantic/API GREEN: 5 passed in 15.66s
node --test tests/test_analysis_ui.mjs
# UI RED: 5 passed, 1 failed, 0 skipped (publicEvidenceEl absent)
# UI GREEN: 6 passed, 0 failed, 0 skipped
/usr/bin/python -m pytest -q tests/test_trainer_evidence.py tests/test_decision_evidence_contract.py tests/test_safe_inventory.py tests/test_meld_provenance.py tests/test_claims.py
# 106 passed in 10.66s (including unchanged frozen-corpus digest assertion)
/usr/bin/python -m pytest -q tests/test_api.py
# 55 passed in 25.57s
/usr/bin/python -m pytest -q tests/test_trainer.py -m 'not slow'
# 37 passed, 1 deselected in 30.86s (slow grading batch intentionally excluded)
node --test tests/*.mjs
# 6 passed, 0 failed, 0 skipped; duration_ms 306.05034
```

Tests cover actual generator/API new→act→get positive provenance, unknown client
source rejection, session scope separation, immutable old prefixes, retained
river/claim provenance, wrong-seat/incomplete/altered/future sources, same-event
and future-only non-evidence, and old/manual fallback. A copied-prefix projector
boundary test moves the declaration later to exercise pre-declaration exclusion;
that boundary test is explicitly **not** claimed as an independently legal game.
The authoritative positive acceptance is the unmodified seeded trainer below.
Full repository/slow suites were not run; no timeout setting was increased. The
previous combined API timeout remains recorded and is not erased by isolated
API success.

### Real local API/browser acceptance (no fake server, production budgets)

```sh
/usr/bin/python -m uvicorn server.api:app --host 127.0.0.1 --port 8766
# GET / and JS modules: 200
# POST /api/trainer/new: 200
# POST /api/trainer/<session>/act: 200 twice
# GET /api/trainer/<session>: 200 (including resume)
```

Browser route: `http://127.0.0.1:8766/`. In 設定 set 指定牌局編號 to **2419** and
整場誰先做莊 to **上家** (actual human seat 1), then press **開桌**. At human step 0 the cutoff
is **1**, seat 0 has declared at event **1**, and all held candidates are
**無法判定**. Double-click **六萬** (normal two-click confirmation), press
**下一手**, choose **過（不鳴）**, then **下一手**. At human step **2**, cutoff
**7**, held **四萬** (tile 3) has seat **0** proof: declaration **1**, retained
own discard **7**, origin **tsumogiri**, discard number **2**. Held **八萬**
(tile 7, the declaration tile) remains indeterminate, as do other opponents.
The row's tooltip reads **宣告 #1 → 棄牌 #7；截止 #7**. A real page reload using the same
session restored that proof. Successful checks reported zero browser errors.

Smoke artifacts are external scratch files, not staged fixture replacements:
`<external-scratch>/browser-api.json`,
`indeterminate.png`, and `positive.png`. They contain actual browser-read API
responses and screenshots. Two supplementary resume attempts initially failed
in the browser harness (an `about:blank` tab denied sessionStorage; navigating to
an identical URL did not reload the app). A true CDP `Page.reload` then verified
resume successfully; these harness failures were not product test passes.

Final follow-up after adding the explicit called-away meld-provenance assertions:
`/usr/bin/python -m pytest -q tests/test_trainer_evidence.py tests/test_claims.py`
returned **15 passed in 21.29s**. Final staged/unstaged whitespace checks and index
preservation were verified separately; a newly appended EOF blank line caught
by the first whitespace check was removed before the final checks.
