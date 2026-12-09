# Stage 01: Intake

## Inputs
- `task.md` (provided in the run directory).
- `feature-map.json` (canonical routes, commands, and invariants at repo root).
- Existing repository files (read-only inspection inside the worktree).

## Process
1. Read `task.md` and `feature-map.json` to map affected routes, commands, invariants, and files.
2. Identify exact in-scope files, out-of-scope boundaries, and any unknowns or spec conflicts.
3. Do NOT edit, create, or delete any repository source code files.
4. Never inspect or reference holdout directories outside the worktree.

## Outputs
- Write `intake.md` (maximum 50 lines) to the designated run directory path containing:
  - Problem summary and goal
  - File inventory (files to inspect/modify and why)
  - Affected `feature-map.json` routes, commands, or invariants
  - Open risks, assumptions, or conflicts requiring spec resolution
