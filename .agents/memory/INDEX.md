# Project Memory Index

This directory stores structured, persistent knowledge for `theoretical-research-pipeline`. Keep `AGENTS.md` concise and store deeper architectural details, decisions, gotchas, and repository state here.

## Memory Files

| File | Purpose | Read When |
| --- | --- | --- |
| [`architecture.md`](./architecture.md) | 10-step execution flow, module interfaces, bundle schema, and fallback chains | Modifying pipeline stages, scripts, templates, or agent prompts |
| [`decisions.md`](./decisions.md) | Architectural Decision Records (ADRs) explaining *why* the pipeline is designed this way | Evaluating refactors, new dependencies, or workflow changes |
| [`gotchas-and-state.md`](./gotchas-and-state.md) | Edge cases, platform/toolchain quirks, testing gaps, and current git/workspace state | Debugging failures, onboarding to a fresh session, or planning next tasks |

## Maintenance Rules

- **Verify before writing:** Record only facts confirmed directly in code, configs, or command outputs.
- **No secrets:** Never store `.env` values, Zenodo tokens, or personal credentials in memory files.
- **Keep entries current:** When a known gap is fixed (e.g., tests added, initial commit pushed) or a new architectural decision is made, update the corresponding file in place rather than appending contradictory notes.
