# AGENTS.md — Judgment Rules

These rules govern engineering judgment that automated linters cannot enforce.

## Boundaries & Isolation
- Never read, write, or modify files outside your assigned git worktree.
- Never inspect, list, read, execute, or reference `../wiki-holdouts` (or any configured holdout directory).
- Never import `_harness/` modules from application code; `_harness/` is strictly control-plane infrastructure.

## Verification Integrity
- Never silence linters, typecheckers, or anti-slop rules to get past `tools/verify.py`; fix the root cause instead.
- If a genuine suppression is unavoidable, link a tracked issue ID (`#123`) and explain why in the commit or review notes.
- Never delete, weaken, or skip existing tests to make a failing check turn green.

## Spec & Scope Discipline
- Respect ICM stage boundaries: `01_intake` and `02_spec` make zero code edits; `03_build` edits only files justified by the spec/task; `04_review` performs a read-only adversarial audit.
- If you encounter a conflict between `task.md`, `spec.md`, existing invariants in `feature-map.json`, or repository behavior, stop and document the conflict clearly instead of guessing silently.
- Avoid opportunistic refactors or unrelated formatting churn outside the task scope.

## Human Gates & Merging
- Never bypass the `02_spec` human approval gate (`spec.md` + `preview.html`).
- Never auto-merge, force-push, or rewrite git history; merging always requires human approval after reviewing `VERIFICATION_PACKET.md`.
