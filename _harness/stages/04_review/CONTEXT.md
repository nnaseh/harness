# Stage 04: Adversarial Pre-Review

## Inputs
- `git diff HEAD` (and untracked changed files inside the worktree).
- `spec.md` (if present) and `task.md` (in the run directory).
- `AGENTS.md` and `feature-map.json`.

## Process
1. Audit `git diff HEAD` adversarially against `spec.md`, `task.md`, `feature-map.json`, and `AGENTS.md`.
2. Check for correctness bugs, missing edge-case tests, scope creep, weakened assertions, broken invariants, or security/isolation violations.
3. Do NOT edit repository source code; this stage is a read-only audit.
4. Report only concrete, evidence-backed blocking defects with exact `file:line` references.

## Outputs
- Write `review.md` (maximum 40 lines) to the designated run directory path.
- List each concrete blocking defect with `file:line`, impact, and required fix — or write `NO BLOCKERS` if none exist.
