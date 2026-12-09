# Playbook: Feature

## Strategy
1. **Contract First:** Follow `spec.md` boundaries and keep public interfaces small and explicit.
2. **Update Canonical Map:** Update `feature-map.json` whenever adding or modifying routes, CLI commands, or system invariants.
3. **Gate Risky Behavior:** Place experimental, high-impact, or externally dependent behavior behind an explicit configuration or feature flag defaulting to safe/off.
4. **Scoped Tests:** Add focused tests covering the happy path, key failure modes, and flag states without broadening scope beyond the spec.
