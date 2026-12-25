# GraphGuard agent handoff

Updated: 2026-12-16. Start with root [AGENTS](../AGENTS.md), then [BUILD_STATUS](BUILD_STATUS.md) and relevant subsystem documentation; the [primary specification](../GraphGuard_Codex_Kickoff_Prompt.md) remains the acceptance authority. Public main is [GraphGuard](https://github.com/ninadnaik03/GraphGuard) at `4b9d8cf`; its [CI](https://github.com/ninadnaik03/GraphGuard/actions/runs/49848027626) passed both jobs. Main requires PRs and both checks. Work here is on `codex/git-history`; preserve existing changes and never publish local/private data. Generated fixtures/PostgreSQL are ignored under `.demo/` and `.local/`.

## Reproduce the current result

From the repository root in PowerShell (Python 3.12, uv, Node/npm, Git required):

```powershell
./scripts/gg.ps1 setup
./scripts/gg.ps1 db-local-up
./scripts/gg.ps1 demo
./scripts/gg.ps1 eval-retrieval
./scripts/gg.ps1 eval-context-equal
./scripts/gg.ps1 eval-context-cases
./scripts/gg.ps1 eval-extraction
./scripts/gg.ps1 eval-extraction-expanded
./scripts/gg.ps1 eval-validator
./scripts/gg.ps1 eval-plan-quality
./scripts/gg.ps1 test-pg
./scripts/gg.ps1 dev
# second terminal
./scripts/gg.ps1 web-dev
./scripts/gg.ps1 web-build
./scripts/gg.ps1 web-e2e
```

`db-local-up` downloads official EDB PostgreSQL 17.12-2 Windows binaries into `.local/`, verifies SHA-256, initializes a loopback-only cluster at port 54329, and starts it. `db-local-stop` stops it. Docker Compose remains an alternative via `db-up`. API docs: `http://127.0.0.1:8000/docs`. `test-pg` creates/drops an isolated real PostgreSQL database. No paid services are used.

## Data flow and file map

1. `config.py`, `workspace.example.json`: operator-controlled roots, repository/service registration, HTTP destinations, SQL namespaces. Never accept arbitrary repository roots from browser input.
2. `ingestion/git.py`, `snapshot.py`, `indexer.py`: bounded committed-object scan, exclusions/secret screening, deterministic snapshot identity, provenance and chunk publication, transactional active pointer, advisory lock. Feature branch: `scan_history` reads only recent ancestors of the indexed commit, caps depth/output/time, filters to admitted indexed paths, and stores `history_commit` nodes plus observed file → commit edges with `git_history` evidence. `history_depth` is 0–50 (default 20); no migration was needed because existing graph/evidence tables support the new kind. `migrations/versions/0001_initial.py` is frozen DDL; 0002–0004 add chunks, stored rendered input, and planning runs.
3. `extractors/*`, `packages/ts-analyzer/analyze.cjs`, `graph/imports.py`, `graph/http.py`: narrow static facts and resolution. Same-module literal FastAPI and Express router mounts compose prefixes; dynamic/multiple mounts remain unresolved. `EXTRACTOR_VERSION=0.5.0` forces fresh snapshots after history changes. All edges carry source/configuration/history evidence; history is contextual and excluded from semantic dependency claims.
4. `retrieval/chunk_index.py`, `retrieval/chunks.py`: persisted source chunks, lexical ranking, bounded expansion, disk BM25 cache. `context/build.py` verifies hashes/coordinates and creates groups. `context/select.py` budgets atomic groups and alias mapping. `api.py` persists exact rendered bundles. `scripts/eval_context_equal.py` renders identical group sets under a shared estimated-token ceiling and writes `.local/eval/context_equal.json`.
5. `planning/schemas.py`, `providers.py`, `expand.py`, `validate.py`, `runner.py`: strict full plan plus compact alias-based model response; server expands aliases into trusted file/edge identities before independent deterministic checks. Fixture or local Ollama provider is explicit. `runner.py` caps model calls at two, enforces a combined budget, repairs invalid claims while freezing unaffected ones, and creates a new immutable bundle for evidence expansion. `PlanningRun` persists attempts/status/usage; `GET /planning-runs/{id}` reads it. Plans and validation results persist. `POST /plans/{id}/validate` validates edited JSON without a model call.
6. `apps/web/src/app/page.tsx`, `globals.css`: Next.js UI with repository state, issue retrieval, graph, context comparison, evidence drawer, planning, real invalid-claim validation, and export. `apps/web/package-lock.json` pins dependencies. On this Windows host the native Next SWC binary failed to load; `web-dev`/`web-build` set the installed WASM compiler path and use Webpack. Typecheck/build passed. `apps/web/e2e.cjs` uses installed Chrome through Playwright Core; a full local UI flow passed. `web-e2e` requires both servers running and accepts `GRAPHGUARD_CHROME_PATH` when Chrome is elsewhere.
7. `scripts/eval_extraction.py`, `eval_validator.py`, `eval_plan_quality.py`, `eval_context_cases.py`, and `generate_eval_corpus.py`: deterministic evaluation. Gold files stay in `fixtures/`, outside indexed roots. The expanded corpus is copied and committed under ignored `.local/eval/repos`; existing copies are verified against templates, never overwritten. Results are JSON/CSV under `.local/eval/`. The original extraction gold was authored after graph inspection and is a regression baseline; the four added decoys extend the corpus to 13 files without new positive relation labels. Plan scoring separates file localization, edit or review scope, omissions and two unsupported controls. See [the blinded review protocol](EVALUATION.md#human-rubric) for the pending human ratings. The 12-case context comparison renders identical group IDs in each pair under a fixed budget and makes zero model calls.

## Verified behavior and limitations

On the history branch, `./scripts/gg.ps1 test-pg` passed 33 Python tests against isolated PostgreSQL, the TypeScript analyzer tests, and Ruff. Tests cover ancestor pinning against a later commit, skipped secret paths, depth 0/1/2, output cap, nine observed source-backed history edges on the demo, API history evidence, and tampered configuration hash rejection. `./scripts/gg.ps1 demo` reindexed under extractor 0.5.0 with 5/9/9 chunks and 2/4/3 history associations. Retrieval, extraction (nine and 13 files), validator, plan-quality, and 12-case offline context evaluations reran; exact current metrics are in `docs/RESULTS.md`. `web-build` and `web-e2e` passed after the history graph change. PostgreSQL and API/web servers are stopped; run `./scripts/gg.ps1 db-local-up` before the next PostgreSQL check.

The fixture planner is intentionally generic and labelled demo. It is suitable for exercising source-linked contracts, not proving a complete solution to the currency issue. No Ollama binary/model was installed or called: the official Windows installer was ~2.04 GB and transfer was too slow to complete; a partial `.local/OllamaSetup.exe` is ignored. Context token counts are conservative `ceil(UTF-8 bytes / 3)` estimates; provider usage is separate. Missing provider counts make cumulative reported usage null, while runner budget reserves a worst-case output allowance. The runner stores raw-output hash/length, not the raw JSON; audit capture remains open. No broad quality or savings claim is justified. All source screening is best effort. A 12-case retrieval evaluation and separate equal-group offline comparison are in `docs/RESULTS.md`.

## Next work in dependency order

1. Review focused diff, push `codex/git-history`, and open a draft PR against protected main. Keep history associations contextual; retrieval ranking with history is separate future work. Then tackle cross-file router mounts.
2. Run a real opt-in local Ollama experiment when Ollama and a model are installed; record server-reported input/output counts, latency, retries, invalid claims, and failures. Compare reference/compact model runs only with the same evidence groups and fixed budgets.
3. Collect independent blinded ratings of the 14 fixture plans and report disagreements separately from structural validation. Then add exact tokenizer support for a selected local model and broader context deduplication.
4. Extend the passing browser flow with accessible plan editing/revalidation, failure and empty states, keyboard checks, and saved-plan reopening. The invalid-claim control already calls the real validator.

Avoid rereading unchanged files wholesale. Use `rg` and targeted views; update this handoff and BUILD_STATUS after each milestone. Do not mark P0 complete until the specification's acceptance cases actually pass.
