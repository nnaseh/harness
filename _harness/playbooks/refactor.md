# Playbook: Refactor

## Strategy
1. **Zero Behavior Change:** External APIs, CLI flags, outputs, error contracts, and `feature-map.json` invariants must remain strictly identical.
2. **Existing Tests Untouched:** Existing tests must pass without weakening assertions or altering expected behavior.
3. **Incremental Clarity:** Keep structural changes focused on the stated refactoring goal; avoid mixing in new features or unrelated bug fixes.
4. **Verify Parity:** Confirm all checks and existing tests pass cleanly after the refactor.
