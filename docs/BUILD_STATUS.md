 # Build status

Updated: 2026-12-16. The [kickoff specification](../GraphGuard_Codex_Kickoff_Prompt.md) is the acceptance authority. See [agent handoff](AGENT_HANDOFF.md) for exact ownership and continuation steps.

Public release checkpoint: [GraphGuard on GitHub](https://github.com/ninadnaik03/GraphGuard), main commit `4b9d8cf`. README, MIT license, contributor/security/conduct policies, templates, roadmap, and CI are published. [CI run](https://github.com/ninadnaik03/GraphGuard/actions/runs/49848027626) passed PostgreSQL and frontend jobs. Main requires PRs and both checks; eight scoped issues are open. Current history work is on `codex/git-history` and is not on main until reviewed/merged.

## Implemented and verified

- PostgreSQL 17 local development server and Alembic migrations 0001–0004, including durable planning runs. The fixture demo migrated and indexed all three repositories on real PostgreSQL.
- Bounded committed Git ingestion, content hashing, atomic active snapshot publication, repeat indexing, failed-job preservation, and concurrent publication checks. On the feature branch, recent ancestor-only changed paths are stored as observed contextual history associations with provenance and explicit depth/time/output caps.
- Python, TypeScript, SQL, HTTP, and direct cross-file import/call extraction with source or trusted configuration provenance. Literal same-module FastAPI and Express router prefixes are supported; dynamic/multiple mounts remain unresolved. Extractor version 0.5.0 prevents stale snapshot reuse after history changes.
- Persisted source chunks, BM25/exact ranking with bounded graph expansion, disk cache scoped to snapshot/content, and retrieval runs.
- Source-verified context groups and persisted reference/compact bundles with reversible aliases, actual serialized bytes, and conservative token estimates. The compact response schema is included in measured input. A fixed-group renderer supports equal-coverage offline comparison.
- Strict plan contract; compact alias-based local-model response expanded to trusted IDs server-side; explicit fixture/demo provider and opt-in loopback Ollama adapter; persisted plans and independent validation. Model attempts are bounded to two calls and a combined estimated/reported token budget; repair freezes unaffected claims and adaptive expansion creates a new immutable bundle. The fixture provider makes generic source review proposals, **not** a semantically complete currency implementation plan.
- API for indexing, graph, freshness, retrieval, context preview, bundles, planning, evidence, and submitted-plan validation.
- Next.js frontend for registered repositories, issue retrieval, ranked files, graph, context inspection/comparison, source drawer, plan/validation, invalid-file demo, and export. It uses the real API.

## Verification performed

- `./scripts/gg.ps1 test-pg`: 33 Python tests passed against isolated PostgreSQL database, TypeScript analyzer tests passed, and Ruff passed on 2026-12-16 after extractor 0.5.0. One upstream Starlette/httpx deprecation warning. CI on published main passed 32 Python tests before this branch.
- Integration assertions cover migration, 2/4/3 source files, evidence on every edge, namespace isolation, cross-file calls, repeated/concurrent indexing, failed-job isolation, freshness/dirty state, persistent chunks, retrieval cache, bundle hash, fixture plan, fabricated file/relationship (including two real nodes), wrong route method/database namespace, wrong bundle, unrelated citation, unsafe/safe create path, tampered source/alias map, and stale snapshot.
- `./scripts/gg.ps1 demo`: fresh history-enabled index with 2/4/3 files, 5/9/9 chunks, and 2/4/3 history associations for web/API/pricing; 2.679 s observed duration. This is one small fixture run, not a benchmark.
- `./scripts/gg.ps1 eval-retrieval`: 12 hand-authored synthetic cases (8 development, 4 heldout), three lexical/graph ablations on nine fixture files. Detailed numbers and caveats: [RESULTS](RESULTS.md). Per-case JSON and CSV are under `.local/eval/`.
- `eval-extraction` and `eval-extraction-expanded`: 11/11 labeled resolved edges found, no extra resolved edges in the scored kinds, no forbidden decoy links or evidence-integrity failures, on nine and 13 committed files respectively. Baseline gold was authored after seeing graph output, so this is a regression diagnostic, not independent accuracy. Expanded corpus adds four dynamic/standalone decoys; no new positive edge labels.
- `eval-validator`: five valid claims accepted and nine invalid claims rejected with expected reason codes; false rejection 0/5 on this small synthetic bundle. `eval-plan-quality`: 12/12 fixture plans structurally valid, but mean proposed-file precision 0.3333 development and 0.3155 heldout after reindexing. One of 12 matched the reference scope, and neither unsupported control elicited abstention. Human review remains pending. See [RESULTS](RESULTS.md).
- `eval-context-cases`: equal-group reference/compact offline rendering succeeded for all 12 issues at the same 6,000 estimated-token ceiling, with zero model calls. Development mean 3,966.6 versus 3,006.6 estimated tokens; heldout 3,970.3 versus 3,010.3. Selected-group relevant-file coverage averaged 0.97 development, 1.00 heldout; one development case missed a labeled file. These are size and file-coverage measures, not model quality.
- `./scripts/gg.ps1 web-build`: TypeScript check and Next.js production build passed after extractor 0.5.0.
- `./scripts/gg.ps1 web-e2e`: headless Chrome/Playwright flow passed against local web/API servers after history reindexing: index, retrieve, open source, compare contexts, fixture plan, inject invalid file and reject it. This is one smoke flow, not a full usability review.
- Mocked API tests cover generation, invalid-alias repair, malformed-output failure, and adaptive expansion with immutable initial bundle. No real Ollama call or paired model experiment. Fixture provider reports 0 model calls; Ollama usage is reported only when supplied by the server. Local Ollama was absent; official installer download did not complete at observed transfer speed.
- Fixed 6,000-estimate-token experiment on the same seven evidence groups: reference 3,951 versus compact 2,991 estimated tokens; 960 fewer (24.3%). These are offline estimates, not model usage or plan-quality evidence. Independent selection chose 7 versus 12 groups. See [RESULTS](RESULTS.md).

## Incomplete P0

- Validator identity tests now include repository, symbol kind/repository, route service/method, namespace, unrelated edit support, fabricated relationships, stale evidence, and tampering. Broader adversarial scoring and claim-level quality evaluation remain incomplete. No real opt-in Ollama smoke test.
- Context selection uses a byte-based token estimate, not the selected model's tokenizer. Adaptive expansion exists, but broader deduplication and quality-preservation evaluation remain incomplete. Raw malformed model output is hashed, not retained for later audit.
- History associations are now stored but are not yet ranked as contextual retrieval signals. Cross-file router mounts, broad parser coverage, and a richer deterministic fixture plan remain incomplete.
- Frontend has one passing browser flow but needs broader accessibility/usability verification. Evaluation now separates extraction, validator, retrieval, and a file-localization plan proxy, but lacks independent held-out extraction, semantic plan review, and paired real-model experiments. P0 acceptance is **not** met.

## Next milestone

Review and push the history branch as a draft PR, then implement cross-file router mounts. Add independent held-out extraction positives and semantic plan review. Run a real Ollama experiment when available; record server-reported usage and failures.
