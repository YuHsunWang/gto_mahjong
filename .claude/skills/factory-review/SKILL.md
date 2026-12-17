---
name: factory-review
description: Review a gto_mahjong pull request or local diff against docs/coding-standards.md before it leaves draft. Use when asked to review a PR or branch in this repository, or before marking a PR ready for review.
---

# Factory review

First-model review for this repository. Codex runs a second, independent
review; both sets of findings must be resolved before a PR leaves draft (see
`AGENTS.md`).

## Steps

1. Read `docs/coding-standards.md` in full. It is the only checklist; do not
   invent rules that are not in it. If a change looks wrong but no rule covers
   it, report it as non-blocking and propose the rule.
2. Get the diff: `gh pr diff <number>` for a PR, or
   `git diff origin/main...HEAD` for a local branch. Read the changed files
   around each hunk, not only the hunk.
3. Check the mechanical gates ran and passed on the current head SHA:
   `gh pr checks <number>`. Do not re-review what a gate already enforces;
   do flag a new `per-file-ignores`, ban or contract change that lacks a reason
   and an issue link.
4. If the change touches `server/static/` or any page a browser check covers,
   open the `browser-evidence` artifact linked in the run summary and look at
   the screenshots for the affected pages.
5. Check that tests cover the behaviour changed, and that a test could fail if
   the logic were wrong.

## Output

One line per finding, most severe first:

```
<blocking|non-blocking> <file>:<line> <what is wrong> | evidence: <rule, test or screenshot> | fix: <suggested change>
```

End with `No blocking findings.` or `N blocking findings.` A finding without
evidence is a question, not a blocker.
