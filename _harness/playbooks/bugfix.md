# Playbook: Bugfix

## Strategy
1. **Reproduce First:** Write a minimal, scoped failing test that reproduces the reported bug before changing production code.
2. **Isolate Root Cause:** Identify the smallest defect causing the failure; avoid speculative workarounds or symptom-masking guards.
3. **Minimal Fix:** Patch only the affected code paths. Do NOT perform opportunistic refactors, renames, or formatting changes outside the bug's scope.
4. **Verify:** Confirm the new regression test fails before the fix and passes afterward alongside existing tests.
