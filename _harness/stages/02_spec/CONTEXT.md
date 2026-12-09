# Stage 02: Spec & Human Preview Gate

## Inputs
- `task.md` (provided in the run directory).
- `intake.md` (produced by Stage 01 in the run directory).
- `feature-map.json` and relevant repository files (read-only).

## Process
1. Distill the highest-risk behavioral, interface, and data decisions into a crisp implementation spec.
2. Define explicit acceptance criteria, touched files, invariants preserved, and verification plan.
3. Build a single-file, self-contained `preview.html` (inline CSS/SVG only, zero external network assets) enabling a 30-second human visual audit of the proposed architecture, UI/UX or data flow, and edge cases.
4. Do NOT edit, create, or delete any repository source code files.

## Outputs
- Write `spec.md` (maximum 80 lines) to the designated run directory path.
- Write self-contained `preview.html` to the designated run directory path.
- Stop immediately so the harness can pause at the human approval gate.
