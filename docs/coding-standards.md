# Coding standards

The single source for what a reviewer (human, Claude or Codex) checks in a
change to this repository. Rules that a tool can check live in the tool
(`pyproject.toml`, `scripts/ruff-quiz.toml`); this file holds the rest. Each
rule names the past mistake it exists to prevent.

## Mechanical gates (CI `quality` job)

| Gate | Command | What it stops |
| --- | --- | --- |
| Ruff correctness rules | `ruff check --no-cache taimahjong server scripts tests` | undefined names, use before assignment, silent redefinitions, duplicate dict keys |
| Quiz ban | `ruff check --no-cache --config scripts/ruff-quiz.toml taimahjong/quiz.py` | rounding the quiz draw horizon with `math.ceil` (BUG-002, `bfa98be`) |
| Dependency direction | `lint-imports --no-cache` | `taimahjong` importing `server`; `tiles` / `shanten` importing upward |

The `browser-evidence` job runs every browser check through
`scripts/run_browser_evidence.sh` and uploads the screenshots.
`scripts/browser_known_failures.tsv` records each known check, issue and
extended regular expression. Only exit code 1 with at least one failure
detail qualifies as known. Every line containing `FAIL`, `Error:` or
`Exception:` must match, including the phone summary, which alone is
insufficient. Other failures fail the job. When a listed check passes,
the job fails until its entry is removed.

A new Ruff rule or ban is added only with a real mistake it would have caught,
and a ban's message must name the replacement. Existing violations get an exact
`per-file-ignores` entry with a reason and an issue link; never a global ignore,
`--exit-zero` or a bulk `--fix`.

## Model correctness

- **Draw horizon.** Count the actor's remaining draws with
  `remaining_draws(...)`; the actor draws again only after four live-wall
  tiles. (BUG-002, `bfa98be`.)
- **Opponent lookups.** Key opponent tables by the opponent's *total* discard
  count (`opponent.lookup_turn`); river length is only the fallback when no
  count is known. (`f59e21d`, `373eb81`.)
- **Calibration.** Pass the session's calibration to every refinement call.
  Two estimates that are compared or subtracted must come from the same model.
  (`2873a61`.)
- **Hidden information.** Never expose an opponent's concealed-kong tiles,
  through the API or to the AI. (`24e5642`, #128.)

## Errors and exceptions

- A refusal (`raise`) names what to do instead, not only what is wrong. (See
  `CLUSTERED_MERGE_REFUSAL` in `taimahjong/moments.py`.)
- An exception to any rule here carries a reason, a tracking issue and the
  alternative considered.

## Comments

- No new `TODO` / `FIXME` without an issue URL on the same line.

## Repository rules

`AGENTS.md` still applies: data-file moves update `catalog/datasets.toml` in
the same commit; user-visible copy passes `tests/test_claims.py`; no `slow`
tests in routine checks; commit messages use a lowercase scope prefix and end
with a `Verification:` line.

## Review output

Each finding: `severity` (blocking / non-blocking), `file:line`, evidence, and
a suggested fix. A finding without evidence is a question, not a blocker.
