# Development roadmap

GraphGuard is **P0 incomplete**. The [primary specification](../GraphGuard_Codex_Kickoff_Prompt.md) remains the acceptance authority; [BUILD_STATUS](BUILD_STATUS.md) records verified progress. Items below are scoped contribution opportunities, not promises or finished features.

## P0 priorities

1. Merge bounded ancestor-only Git history from draft PR #9. Its changed-path associations are contextual provenance, not dependencies.
2. Merge the named-import FastAPI and Express cross-file router work on `codex/router-mounts`; then extend to namespace/default imports and re-exports with source-backed tests. Keep dynamic and multiply mounted cases explicit unknowns.
3. Merge the seven-file pre-labeled held-out extraction corpus, then expand its positive patterns and obtain independent label review. Keep gold outside indexed roots.
4. Improve the fixture planner's proposed-file precision while retaining its explicit deterministic/demo label. Add a semantic plan-review rubric for necessary edits, ordering, compatibility, risks, and verification.
5. Run opt-in paired local Ollama inference with equal evidence coverage, fixed settings/budgets, model-reported tokens, latency, retries, failures, and validation results. Add compatible tokenizer accounting when available.
6. Complete frontend plan editing/reopening, accessible keyboard/error states, and the remaining acceptance demo checks.

## P1 after P0

Incremental indexing, dirty-worktree snapshots, optional embeddings, wider ORM/language support, hosted models with explicit consent and limits, external benchmark adapters, and a separately isolated opt-in command runner. These are deferred to avoid claiming unsupported capabilities.

Choose an independent issue with clear acceptance tests; see [CONTRIBUTING](../CONTRIBUTING.md) and the [documentation index](INDEX.md).
