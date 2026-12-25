# Measured results

Updated: 2026-12-16. This report describes a **small hand-authored synthetic fixture benchmark**, not general cross-repository performance. Gold files are in [evaluation_cases.json](../fixtures/evaluation_cases.json), outside all indexed roots. Eight cases are labeled development and four heldout. Labels were authored for this project and have not been independently reviewed. The corpus has only nine source files and 23 persisted chunks, so Recall@10 and Recall@20 are often identical to candidate-set coverage.

## Reproduce

```powershell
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
```

`eval-retrieval` writes complete per-case ranks, settings, scores, cache status, and latency to ignored `.local/eval/retrieval.json`, plus metric rows in `.local/eval/retrieval.csv`. It fails if a gold file is absent from the indexed corpus. The run below used workspace snapshot `92d63775b1d64b2676b440a986792fca6e160e7a8084092ea565bab1643e6ef6` (extractor 0.5.0), default lexical limit 30, eight graph seeds, two hops, and 100 visited-file cap. All ablations used the same source chunks, issue text, and labels. History associations are excluded from dependency traversal. No model was called.

## File-level retrieval ablation

| Split | Method | Mean Recall@5 | Mean Recall@10 | Mean MRR | Mean returned files |
| --- | --- | ---: | ---: | ---: | ---: |
| Development (8) | BM25 | 0.9479 | 0.9479 | 0.8542 | 5.375 |
| Development (8) | BM25 + exact | 0.9479 | 0.9479 | 0.8750 | 5.875 |
| Development (8) | BM25 + exact + graph | 0.9479 | 1.0000 | 0.8750 | 7.750 |
| Heldout (4) | BM25 | 0.8333 | 1.0000 | 0.8125 | 6.000 |
| Heldout (4) | BM25 + exact | 0.9167 | 1.0000 | 0.7083 | 6.250 |
| Heldout (4) | BM25 + exact + graph | 0.9167 | 1.0000 | 0.7083 | 8.000 |

Mean Recall@20 equals Recall@10 for every row because no variant returned more than nine files. Graph expansion increased candidate coverage in development cases while enlarging the impact set; it did not improve heldout Recall@10 or MRR. The short list and handcrafted labels limit interpretation. No tuning was performed on the heldout labels in this run.

## Other observed measurements

- One `./scripts/gg.ps1 demo` fresh index with history enabled: 2/4/3 files, 5/9/9 chunks, and 2/4/3 history associations for checkout-web/checkout-api/pricing-service; 2.679 seconds reported indexing duration. Timing is one local run, not a distribution.
- The three demo repositories each have one ancestor commit in the configured depth. The nine history edges therefore show revision-pinned changed-path provenance, not useful recency discrimination or a measured ranking gain. History nodes and evidence were excluded from the retrieval ablation's semantic dependency links.
- `./scripts/gg.ps1 test-pg`: 33 Python tests, the TypeScript analyzer test, and Ruff passed after bounded history extraction. One upstream Starlette/httpx deprecation warning.
- `./scripts/gg.ps1 web-build` passed TypeScript checking and production compilation. `./scripts/gg.ps1 web-e2e` passed one headless Chrome/Playwright flow against the local API and UI: indexing, retrieval, source inspection, context comparison, fixture plan, and invalid file rejection. No broader accessibility or usability score was measured.
- Older two-group offline context example: 724 reference versus 663 compact **estimated** tokens, 2,172 versus 1,987 serialized bytes. This example does not include the production plan schema and does not demonstrate quality preservation or model token savings. See [context accounting](CONTEXT_EFFICIENCY.md).
- The current independent selection on the currency issue under a 6,000 estimated-token ceiling chose 7 reference groups (3,951 estimated tokens) versus 12 compact groups (3,645). This is a coverage difference, so it must not be used as a paired efficiency result.

## Equal-coverage offline context experiment

`eval-context-equal` used the same indexed snapshot and issue, fixed the **same seven source-backed groups in the same order**, asserted all six essential groups were included, and rendered both formats under the same 6,000 estimated-token ceiling. The input SHA-256 values, exact group IDs, serialized bytes, and accounting are in `.local/eval/context_equal.json`.

| Format | Groups | Serialized bytes | Estimated input tokens |
| --- | ---: | ---: | ---: |
| Reference | 7 | 11,853 | 3,951 |
| Compact | 7 | 8,973 | 2,991 |

Compact used 960 fewer **estimated** tokens (24.3%) on this fixed fixture. The estimate is `ceil(UTF-8 bytes / 3)`, not model tokenizer usage. There were zero model calls, so plan quality and actual token savings remain unmeasured.

`eval-context-cases` repeated fixed-group rendering for all 12 labeled issues with the same 6,000 estimated-token ceiling, schema, snapshot, and exact group IDs in each pair. All 12 paired renders fit; there were zero model calls. Development (8) mean reference/compact input was **3,966.6 / 3,006.6 estimated tokens**, with mean labeled-file coverage in delivered evidence **0.97** (minimum 0.75). Heldout (4) was **3,970.3 / 3,010.3**, with coverage **1.00**. Each pair differed by 960 estimated tokens; the small corpus repeatedly selected seven groups, so these are correlated packaging observations, not 12 independent model-quality trials. Per-case group IDs, missing labeled files, bytes, and estimates are in `.local/eval/context_cases.json`. The `order-write` case missed one labeled file, so full required-file coverage is not established.

## Extraction and validator diagnostics

`eval-extraction` scores resolved import, local call, HTTP link, route declaration, and SQL table edges against [reviewed identities](../fixtures/extraction_gold.json). The nine-file baseline emitted all 11 labeled positive edges and none of three labeled forbidden edges: precision 11/11, recall 11/11, F1 1.00. All 11 edges had present, hash-valid, in-range source/configuration evidence; five unresolved references remained. The expanded run separately copied the templates, added four dynamic/reflection/standalone decoys, committed 13 files, and indexed them through the normal pipeline. It again emitted 11/11 labeled edges, no forbidden edge, no provenance failure, and nine unresolved references. Detailed edge identities and per-relation scores are in `.local/eval/extraction.json` and `.local/eval/extraction_expanded.json`; CSV files are adjacent. The extra files add negative/unknown coverage, not new positive relationship labels. The baseline labels were authored after inspecting the graph, so these numbers are a **regression diagnostic**, not held-out extraction accuracy or evidence of generalization.

`eval-validator` scores [five valid and nine adversarial claims](../fixtures/validator_cases.json) against the persisted snapshot. All five valid claims were accepted, all nine invalid claims rejected, and all nine expected reason codes appeared. Invalid-claim rejection was 9/9; false rejection was 0/5. Cases cover file/symbol/route/database/relationship identity, wrong repository, missing file/symbol, unrelated/out-of-bundle evidence, wrong method/service/namespace, and a fabricated relationship. Results are in `.local/eval/validator.json` and `.csv`. The benchmark uses a broad synthetic bundle to isolate validator identity checks; it does not measure model behavior or arbitrary plan correctness.

## Fixture plan scope

On macOS with PostgreSQL 17.9, the original scorer at `1733423` and the [extended scorer](EVALUATION.md#plan-scope-and-blinded-review) produced identical results for every original case field on the same nine-file snapshot. The provider, retrieval and validator are unchanged. Both runs made zero model calls.

| Split | Structurally valid | Mean file precision / recall (before and after) | Scope matches (new) | Missing verification / risk (new) |
| --- | --- | --- | --- | --- |
| Development | 8/8 | 0.3333 / 0.9688 | 1/8 | 8/8 and 8/8 |
| Heldout | 4/4 | 0.3155 / 1.0000 | 0/4 | 4/4 and 4/4 |
| Unsupported controls (new) | 2/2 | N/A | 0/2 | N/A |

Only `currency-flow` matched the reference scope. All eight edit plans named the required files. On heldout, `historical-orders` proposed three extra edits. The read-only `direct-pricing-health`, `dynamic-endpoint` and `duplicate-orders` proposed six, seven and seven edits respectively. Both unsupported requests prompted six edits each despite a generic unknown. See `.local/eval/plan_quality.json` and `.csv` for individual paths and omissions.

No human reviewers participated (0/14 plans rated, disagreement unavailable). All five rubric dimensions remain null. These diagnostics measure scope and omissions only. They do not demonstrate improved plan quality.

## Local model experiment status

The opt-in Ollama experiment was attempted on 2026-12-16. No Ollama command or loopback server was present. The official Windows installer was 2,044,830,112 bytes; `winget` stalled and a direct download progressed too slowly to complete. **No model call was made**, so there are no model-reported tokens, latency, validation outcomes, or retries to report. Mock transport tests verify usage propagation and bounded failure accounting, but are not substitutes for a real run.

## Not measured yet

Independent held-out extraction accuracy, semantic plan quality, broader validator false rejection, paired model usage, real-model retries, cost, human review, and broader browser usability. P0 evaluation remains incomplete.
