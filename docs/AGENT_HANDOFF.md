# GraphGuard agent handoff

Updated: 2026-12-16. Start with root [AGENTS](../AGENTS.md), then [BUILD_STATUS](BUILD_STATUS.md) and only relevant subsystem documentation; the [primary specification](../GraphGuard_Codex_Kickoff_Prompt.md) remains the acceptance authority. Public [GraphGuard](https://github.com/ninadnaik03/GraphGuard) main is at `4b9d8cf` with passing CI and required PR checks. History draft [PR #9](https://github.com/ninadnaik03/GraphGuard/pull/9) and router draft [PR #10](https://github.com/ninadnaik03/GraphGuard/pull/10) passed both checks. Held-out work is stacked draft [PR #11](https://github.com/ninadnaik03/GraphGuard/pull/11), with CI pending. This checkout is `codex/heldout-extraction`, based on the router branch; none is merged. Preserve existing work and never publish local/private data. Generated fixtures/PostgreSQL are ignored under `.demo/` and `.local/`.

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
./scripts/gg.ps1 eval-extraction-heldout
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
2. `ingestion/git.py`, `snapshot.py`, `indexer.py`: bounded committed-object scan, exclusions/secret screening, deterministic snapshot identity, provenance and chunk publication, transactional active pointer, advisory lock. `migrations/versions/0001_initial.py` is frozen DDL; 0002–0004 add chunks, stored rendered input, and planning runs.
3. `extractors/*`, `packages/ts-analyzer/analyze.cjs`, `graph/imports.py`, `graph/http.py`: narrow static facts and resolution. On this branch, named imported FastAPI and Express routers compose one literal mount prefix after path-scoped import resolution. A resolved HTTP edge cites call, destination configuration, route, mount, and import evidence. Same-file mounts now cite the mount line too. Dynamic, absent, and multiple mounts produce explicit unknowns and no resolved HTTP edge. Namespace/default imports and router re-exports remain unsupported. `EXTRACTOR_VERSION=0.6.0` prevents stale snapshot reuse after both this and history work merge; history PR itself uses 0.5.0.
4. `retrieval/chunk_index.py`, `retrieval/chunks.py`: persisted source chunks, lexical ranking, bounded expansion, disk BM25 cache. `context/build.py` verifies hashes/coordinates and creates groups. `context/select.py` budgets atomic groups and alias mapping. `api.py` persists exact rendered bundles. `scripts/eval_context_equal.py` renders identical group sets under a shared estimated-token ceiling and writes `.local/eval/context_equal.json`.
5. `planning/schemas.py`, `providers.py`, `expand.py`, `validate.py`, `runner.py`: strict full plan plus compact alias-based model response; server expands aliases into trusted file/edge identities before independent deterministic checks. Fixture or local Ollama provider is explicit. `runner.py` caps model calls at two, enforces a combined budget, repairs invalid claims while freezing unaffected ones, and creates a new immutable bundle for evidence expansion. `PlanningRun` persists attempts/status/usage; `GET /planning-runs/{id}` reads it. Plans and validation results persist. `POST /plans/{id}/validate` validates edited JSON without a model call.
6. `apps/web/src/app/page.tsx`, `globals.css`: Next.js UI with repository state, issue retrieval, graph, context comparison, evidence drawer, planning, real invalid-claim validation, and export. `apps/web/package-lock.json` pins dependencies. On this Windows host the native Next SWC binary failed to load; `web-dev`/`web-build` set the installed WASM compiler path and use Webpack. Typecheck/build passed. `apps/web/e2e.cjs` uses installed Chrome through Playwright Core; a full local UI flow passed. `web-e2e` requires both servers running and accepts `GRAPHGUARD_CHROME_PATH` when Chrome is elsewhere.
7. `scripts/eval_extraction.py`, `eval_validator.py`, `eval_plan_quality.py`, `eval_context_cases.py`, and corpus generators: deterministic evaluation. Gold files stay in `fixtures/`, outside indexed roots. Expanded and held-out corpora are copied and committed under ignored `.local/eval/`; existing copies are verified against templates, never overwritten. Results are JSON/CSV under `.local/eval/`. Original extraction gold was authored after graph inspection; the new seven-file corpus and six labels were committed before its first index run. The evaluator accepts `--gold` and `--result-stem`; the original default is preserved. Plan quality scoring measures proposed-file localization only; semantic rubric fields remain null. The 12-case context comparison renders identical group IDs under a fixed budget and makes zero model calls.

## Verified behavior and limitations

Real PostgreSQL integration tests passed for migration through 0004, 2/4/3 fixture files, provenance, repeat and failed indexing, concurrent publication, namespace isolation, retrieval/cache, context bundles, identity-sensitive plan validation, model repair and adaptive expansion with original bundle immutability, and stale snapshots. On this branch `test-pg` passed 35 Python tests, TypeScript analyzer checks, and Ruff. New cases index real Git repos with cross-file FastAPI/Express mounts and confirm five citations; a second mount suppresses the relationship. `demo` reindexed extractor 0.6.0 with 5/9/9 chunks in 2.553 seconds. `eval-extraction` found 11/11 baseline labels, none forbidden, and no provenance failures; `web-build` passed. Other evaluation numbers in `docs/RESULTS.md` belong to the earlier 0.4.0 snapshot; no paired model result is claimed. PostgreSQL is running; API/web servers are stopped. `web-e2e` passed on main before this branch but was not rerun after it.

Held-out extraction indexed seven committed files across three local repositories under extractor 0.6.0, found 6/6 pre-labeled relationships, no extras in scored kinds, no forbidden decoy link, and no provenance failures. Nine references stayed unresolved. A second run reused the same snapshot and repeated the scores. These labels are author-reviewed before execution, not independently human reviewed. `test-pg` still passed 35 Python tests, TypeScript analyzer, and Ruff after evaluator changes.

The fixture planner is intentionally generic and labelled demo. It is suitable for exercising source-linked contracts, not proving a complete solution to the currency issue. No Ollama binary/model was installed or called: the official Windows installer was ~2.04 GB and transfer was too slow to complete; a partial `.local/OllamaSetup.exe` is ignored. Context token counts are conservative `ceil(UTF-8 bytes / 3)` estimates; provider usage is separate. Missing provider counts make cumulative reported usage null, while runner budget reserves a worst-case output allowance. The runner stores raw-output hash/length, not the raw JSON; audit capture remains open. No broad quality or savings claim is justified. All source screening is best effort. A 12-case retrieval evaluation and separate equal-group offline comparison are in `docs/RESULTS.md`.

## Next work in dependency order

1. Review stacked draft PR #11 and CI. Merge history PR #9 first, rebase router PR #10, then rebase held-out work and rerun checks before merging through protected main. Extend the small held-out corpus and seek independent review of its labels.
2. Run a real opt-in local Ollama experiment when Ollama and a model are installed; record server-reported input/output counts, latency, retries, invalid claims, and failures. Compare reference/compact model runs only with the same evidence groups and fixed budgets.
3. Add a blinded human plan-quality rubric and score necessary edits, verification, risks, and issue satisfaction separately from structural validation. Then add exact tokenizer support for a selected local model and broader context deduplication.
4. Extend the passing browser flow with accessible plan editing/revalidation, failure and empty states, keyboard checks, and saved-plan reopening. The invalid-claim control already calls the real validator.

Avoid rereading unchanged files wholesale. Use `rg` and targeted views; update this handoff and BUILD_STATUS after each milestone. Do not mark P0 complete until the specification's acceptance cases actually pass.
