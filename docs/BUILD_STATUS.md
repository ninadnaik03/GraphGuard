 # Build status

Updated: 2026-12-16. The [kickoff specification](../GraphGuard_Codex_Kickoff_Prompt.md) is the acceptance authority. See [agent handoff](AGENT_HANDOFF.md) for exact ownership and continuation steps.

Public [GraphGuard](https://github.com/ninadnaik03/GraphGuard) main is at `4b9d8cf`; its [CI](https://github.com/ninadnaik03/GraphGuard/actions/runs/49848027626) passed. Main requires PRs and both checks; eight issues are open. Bounded history [PR #9](https://github.com/ninadnaik03/GraphGuard/pull/9), router mounts [PR #10](https://github.com/ninadnaik03/GraphGuard/pull/10), and stacked held-out extraction [PR #11](https://github.com/ninadnaik03/GraphGuard/pull/11) are drafts with passing backend/frontend checks. None is merged yet.

## Implemented and verified

- PostgreSQL 17 local development server and Alembic migrations 0001–0004, including durable planning runs. The fixture demo migrated and indexed all three repositories on real PostgreSQL.
- Bounded committed Git ingestion, content hashing, atomic active snapshot publication, repeat indexing, failed-job preservation, and concurrent publication checks.
- Python, TypeScript, SQL, HTTP, and direct cross-file import/call extraction with source or trusted configuration provenance. This branch resolves literal named-import FastAPI and Express router mounts, including alias imports and route/mount/import evidence. Dynamic, unmounted, and multiply mounted routes remain explicit unknowns. Extractor version 0.6.0 forces fresh snapshots after this branch and the history branch are combined.
- Persisted source chunks, BM25/exact ranking with bounded graph expansion, disk cache scoped to snapshot/content, and retrieval runs.
- Source-verified context groups and persisted reference/compact bundles with reversible aliases, actual serialized bytes, and conservative token estimates. The compact response schema is included in measured input. A fixed-group renderer supports equal-coverage offline comparison.
- Strict plan contract; compact alias-based local-model response expanded to trusted IDs server-side; explicit fixture/demo provider and opt-in loopback Ollama adapter; persisted plans and independent validation. Model attempts are bounded to two calls and a combined estimated/reported token budget; repair freezes unaffected claims and adaptive expansion creates a new immutable bundle. The fixture provider makes generic source review proposals, **not** a semantically complete currency implementation plan.
- API for indexing, graph, freshness, retrieval, context preview, bundles, planning, evidence, and submitted-plan validation.
- Next.js frontend for registered repositories, issue retrieval, ranked files, graph, context inspection/comparison, source drawer, plan/validation, invalid-file demo, and export. It uses the real API.

## Verification performed

- `./scripts/gg.ps1 test-pg`: 35 Python tests passed against isolated PostgreSQL database, TypeScript analyzer tests passed, and Ruff passed on 2026-12-16 on this branch. Cross-file FastAPI/Express mounts resolved with five evidence references; two mounts per router produced no HTTP relationship. One upstream Starlette/httpx deprecation warning.
- Integration assertions cover migration, 2/4/3 source files, evidence on every edge, namespace isolation, cross-file calls, repeated/concurrent indexing, failed-job isolation, freshness/dirty state, persistent chunks, retrieval cache, bundle hash, fixture plan, fabricated file/relationship (including two real nodes), wrong route method/database namespace, wrong bundle, unrelated citation, unsafe/safe create path, tampered source/alias map, and stale snapshot.
- `./scripts/gg.ps1 demo`: successful fresh index under extractor 0.6.0 with 2/4/3 files and 5/9/9 chunks for web/API/pricing; 2.553 s observed indexing duration. This is one small fixture run, not a benchmark.
- `./scripts/gg.ps1 eval-retrieval`: 12 hand-authored synthetic cases (8 development, 4 heldout), three lexical/graph ablations on nine fixture files. Detailed numbers and caveats: [RESULTS](RESULTS.md). Per-case JSON and CSV are under `.local/eval/`.
- `eval-extraction` and `eval-extraction-expanded`: 11/11 labeled resolved edges found, no extra resolved edges in the scored kinds, no forbidden decoy links or evidence-integrity failures, on nine and 13 committed files respectively. Baseline gold was authored after seeing graph output, so this is a regression diagnostic, not independent accuracy. Expanded corpus adds four dynamic/standalone decoys; no new positive edge labels.
- `eval-extraction-heldout`: seven new source files and six positive labels were committed before the first index run. Six of six labels found, zero extra resolved relationships in the three scored kinds, zero forbidden decoy links, zero provenance failures, nine unresolved references. Reindex reused the snapshot and repeated the result. This tiny author-labeled corpus is not independently reviewed or a broad accuracy claim.
- `eval-validator`: five valid claims accepted and nine invalid claims rejected with expected reason codes; false rejection 0/5 on this small synthetic bundle. `eval-plan-quality`: 12/12 fixture plans structurally valid, but mean proposed-file precision 0.3333 development and 0.2976 heldout. Semantic quality remains unrated. See [RESULTS](RESULTS.md).
- `eval-context-cases`: equal-group reference/compact offline rendering succeeded for all 12 issues at the same 6,000 estimated-token ceiling, with zero model calls. Development mean 3,966.6 versus 3,006.6 estimated tokens; heldout 3,960.5 versus 3,000.5. Selected-group relevant-file coverage averaged 0.97 development, 1.00 heldout; one development case missed a labeled file. These are size and file-coverage measures, not model quality.
- `./scripts/gg.ps1 web-build`: TypeScript check and Next.js production build passed on this branch.
- `./scripts/gg.ps1 web-e2e`: headless Chrome/Playwright flow passed against local web/API servers after reindexing: index, retrieve, open source, compare contexts, fixture plan, inject invalid file and reject it. This is one smoke flow, not a full usability review.
- Mocked API tests cover generation, invalid-alias repair, malformed-output failure, and adaptive expansion with immutable initial bundle. No real Ollama call or paired model experiment. Fixture provider reports 0 model calls; Ollama usage is reported only when supplied by the server. Local Ollama was absent; official installer download did not complete at observed transfer speed.
- Fixed 6,000-estimate-token experiment on the same seven evidence groups: reference 3,951 versus compact 2,991 estimated tokens; 960 fewer (24.3%). These are offline estimates, not model usage or plan-quality evidence. Independent selection chose 7 versus 12 groups. See [RESULTS](RESULTS.md).

## Incomplete P0

- Validator identity tests now include repository, symbol kind/repository, route service/method, namespace, unrelated edit support, fabricated relationships, stale evidence, and tampering. Broader adversarial scoring and claim-level quality evaluation remain incomplete. No real opt-in Ollama smoke test.
- Context selection uses a byte-based token estimate, not the selected model's tokenizer. Adaptive expansion exists, but broader deduplication and quality-preservation evaluation remain incomplete. Raw malformed model output is hashed, not retained for later audit.
- Bounded Git history is in PR #9, and narrow named-import cross-file router mounts are implemented on this branch. General framework base paths, namespace/default router imports, broad parser coverage, and a richer deterministic fixture plan remain incomplete.
- Frontend has one passing browser flow but needs broader accessibility/usability verification. Evaluation now includes a pre-labeled held-out extraction corpus but lacks independent human review, semantic plan review, and paired real-model experiments. P0 acceptance is **not** met.

## Next milestone

Review PR #11 and its CI. Merge history before router mounts, then rebase both dependent branches and rerun checks. Next add semantic plan review and expand extraction beyond the seven-file corpus. Local Ollama command/API remain unavailable, so the real model experiment still needs an installed local runtime and model; record server-reported usage and failures when it runs.
