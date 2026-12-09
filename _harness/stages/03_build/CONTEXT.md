# Stage 03: Build

## Inputs
- `task.md` (provided in the run directory).
- `spec.md` (if present in ICM mode).
- `AGENTS.md` (judgment rules at repo root) and the active playbook.
- Compressed failure feedback from `tools/verify.py` (on retry attempts only).

## Process
1. Implement the requested change strictly within the scope defined by `spec.md` (or `task.md` in YOLO mode) and the active playbook.
2. Follow all judgment rules in `AGENTS.md`: never edit outside the worktree, never access holdouts, and never silence linters to pass verification.
3. Add or update scoped tests covering the behavior and edge cases.
4. If retrying after a `tools/verify.py` failure, resolve the reported root causes directly without introducing unrelated edits.
5. If a genuine spec conflict blocks safe implementation, stop and document the conflict clearly.

## Outputs
- Minimal, verified code and test changes inside the assigned git worktree.
- Clean working tree ready for `python3 tools/verify.py --changed`.
