# Measured results

Updated: 2026-12-16. This report describes a **small hand-authored synthetic fixture benchmark**, not general cross-repository performance. Gold files are in [evaluation_cases.json](../fixtures/evaluation_cases.json), outside all indexed roots. Eight cases are labeled development and four heldout. Labels were authored for this project and have not been independently reviewed. The corpus has only nine source files and 23 persisted chunks, so Recall@10 and Recall@20 are often identical to candidate-set coverage.

Router branch checkpoint: extractor 0.6.0 `demo` indexed 2/4/3 files and `eval-extraction` found 11/11 existing labels, with no forbidden edges or provenance failures. The retrieval, validator, plan-quality, and context numbers below came from extractor 0.4.0 and were not rerun on this branch. No model call was made.

Held-out extraction checkpoint: `fixtures/heldout/gold.json` and its seven source files were committed before the first analyzer run. On extractor 0.6.0, `./scripts/gg.ps1 eval-extraction-heldout` found all 6/6 pre-labeled relationships across three repositories (2 imported router HTTP links, 2 imports, 2 route declarations), emitted 0 extra relationships in the scored kinds, emitted no forbidden decoy link, and found 0 provenance failures. It reported 9 unresolved references, including external imports and intentionally unmounted/dynamic routes. A second run reused the same snapshot and repeated the scores. This is a small author-labeled held-out regression corpus, not independent human review or a general accuracy estimate. The full report is ignored at `.local/eval/extraction_heldout.json`.

## Reproduce

```powershell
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
```

`eval-retrieval` writes complete per-case ranks, settings, scores, cache status, and latency to ignored `.local/eval/retrieval.json`, plus metric rows in `.local/eval/retrieval.csv`. It fails if a gold file is absent from the indexed corpus. The run below used workspace snapshot `50d60c5bf67c1ff9f8ee9ceebf9211dba3f2c30d3678340296ac522df758a6e8` (extractor 0.4.0), default lexical limit 30, eight graph seeds, two hops, and 100 visited-file cap. All ablations used the same source chunks, issue text, and labels. No model was called.

## File-level retrieval ablation

| Split | Method | Mean Recall@5 | Mean Recall@10 | Mean MRR | Mean returned files |
| --- | --- | ---: | ---: | ---: | ---: |
| Development (8) | BM25 | 0.9479 | 0.9479 | 0.8542 | 5.375 |
| Development (8) | BM25 + exact | 0.9479 | 0.9479 | 0.8750 | 5.875 |
| Development (8) | BM25 + exact + graph | 0.9479 | 1.0000 | 0.8750 | 7.750 |
| Heldout (4) | BM25 | 0.8333 | 1.0000 | 0.8125 | 6.000 |
| Heldout (4) | BM25 + exact | 0.9167 | 1.0000 | 0.6875 | 6.250 |
| Heldout (4) | BM25 + exact + graph | 0.9167 | 1.0000 | 0.6875 | 8.000 |

Mean Recall@20 equals Recall@10 for every row because no variant returned more than nine files. Graph expansion increased candidate coverage in development cases while enlarging the impact set; it did not improve heldout Recall@10 or MRR. The short list and handcrafted labels limit interpretation. No tuning was performed on the heldout labels in this run.

## Other observed measurements

- One `./scripts/gg.ps1 demo` fresh index: 2/4/3 files and 5/9/9 chunks for checkout-web/checkout-api/pricing-service; 5.98 seconds reported indexing duration. Timing is one local run, not a distribution.
- `./scripts/gg.ps1 test-pg`: 32 Python tests, the TypeScript analyzer test, and Ruff passed after the router-prefix changes. One upstream Starlette/httpx deprecation warning.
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

`eval-context-cases` repeated fixed-group rendering for all 12 labeled issues with the same 6,000 estimated-token ceiling, schema, snapshot, and exact group IDs in each pair. All 12 paired renders fit; there were zero model calls. Development (8) mean reference/compact input was **3,966.6 / 3,006.6 estimated tokens**, with mean labeled-file coverage in delivered evidence **0.97** (minimum 0.75). Heldout (4) was **3,960.5 / 3,000.5**, with coverage **1.00**. Each pair differed by 960 estimated tokens; the small corpus repeatedly selected seven groups, so these are correlated packaging observations, not 12 independent model-quality trials. Per-case group IDs, missing labeled files, bytes, and estimates are in `.local/eval/context_cases.json`. The `order-write` case missed one labeled file, so full required-file coverage is not established.

## Extraction and validator diagnostics

`eval-extraction` scores resolved import, local call, HTTP link, route declaration, and SQL table edges against [reviewed identities](../fixtures/extraction_gold.json). The nine-file baseline emitted all 11 labeled positive edges and none of three labeled forbidden edges: precision 11/11, recall 11/11, F1 1.00. All 11 edges had present, hash-valid, in-range source/configuration evidence; five unresolved references remained. The expanded run separately copied the templates, added four dynamic/reflection/standalone decoys, committed 13 files, and indexed them through the normal pipeline. It again emitted 11/11 labeled edges, no forbidden edge, no provenance failure, and nine unresolved references. Detailed edge identities and per-relation scores are in `.local/eval/extraction.json` and `.local/eval/extraction_expanded.json`; CSV files are adjacent. The extra files add negative/unknown coverage, not new positive relationship labels. The baseline labels were authored after inspecting the graph, so these numbers are a **regression diagnostic**, not held-out extraction accuracy or evidence of generalization.

`eval-validator` scores [five valid and nine adversarial claims](../fixtures/validator_cases.json) against the persisted snapshot. All five valid claims were accepted, all nine invalid claims rejected, and all nine expected reason codes appeared. Invalid-claim rejection was 9/9; false rejection was 0/5. Cases cover file/symbol/route/database/relationship identity, wrong repository, missing file/symbol, unrelated/out-of-bundle evidence, wrong method/service/namespace, and a fabricated relationship. Results are in `.local/eval/validator.json` and `.csv`. The benchmark uses a broad synthetic bundle to isolate validator identity checks; it does not measure model behavior or arbitrary plan correctness.

## Fixture plan-quality proxy

`eval-plan-quality` runs the deterministic fixture provider on all 12 labeled issues through real retrieval and compact context, then validates claims and scores proposed file paths against file relevance labels. All 12 plans passed structural validation and were nonempty. Development (8): mean proposed-file precision **0.3333**, recall **0.9688**. Held-out (4): mean precision **0.2976**, recall **1.0000**. The low precision shows that generic fixture plans propose many extra files even though citations pass. Per-case files and scores are in `.local/eval/plan_quality.json` and `.csv`. Relevant-file labels are a localization proxy; necessary edits, issue satisfaction, compatibility, ordering, and verification adequacy have **not** been rated. No claim of semantic plan correctness follows from structural validity.

## Local model experiment status

The opt-in Ollama experiment was attempted on 2026-12-16. No Ollama command or loopback server was present. The official Windows installer was 2,044,830,112 bytes; `winget` stalled and a direct download progressed too slowly to complete. **No model call was made**, so there are no model-reported tokens, latency, validation outcomes, or retries to report. Mock transport tests verify usage propagation and bounded failure accounting, but are not substitutes for a real run.

## Not measured yet

Independent held-out extraction accuracy, semantic plan quality, broader validator false rejection, paired model usage, real-model retries, cost, human review, and broader browser usability. P0 evaluation remains incomplete.
