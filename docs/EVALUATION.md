# Evaluation protocol

GraphGuard's [measured results](RESULTS.md) are from small synthetic fixtures. Gold labels live under `fixtures/`, outside indexed repositories. Run `./scripts/gg.ps1 db-local-up` and `./scripts/gg.ps1 demo` before the commands below. All deterministic evaluations use PostgreSQL and make zero model calls.

| Command | Unit scored | Output |
| --- | --- | --- |
| `./scripts/gg.ps1 eval-retrieval` | 12 issues, file Recall@5/10/20 and MRR, three retrieval variants | `.local/eval/retrieval.json`, `.csv` |
| `./scripts/gg.ps1 eval-extraction` | 11 labeled resolved edges, three forbidden links, evidence integrity | `.local/eval/extraction.json`, `.csv` |
| `./scripts/gg.ps1 eval-extraction-expanded` | Same edge labels on a separate 13-file committed corpus with four extra decoys | `.local/eval/extraction_expanded.json`, `.csv` |
| `./scripts/gg.ps1 eval-validator` | Five valid and ten adversarial claims; acceptance, rejection, reason codes | `.local/eval/validator.json`, `.csv` |
| `./scripts/gg.ps1 eval-plan-quality` | Fixture plan proposed-file precision/recall, structural validity, nonempty plans | `.local/eval/plan_quality.json`, `.csv` |
| `./scripts/gg.ps1 eval-context-equal` | One fixed seven-group reference/compact serialization | `.local/eval/context_equal.json` |
| `./scripts/gg.ps1 eval-context-cases` | Twelve fixed-group pairs at a shared 6,000 estimated-token ceiling | `.local/eval/context_cases.json` |

The extraction labels were written after inspecting the baseline graph. They catch regressions but cannot establish independent extraction accuracy. The expanded corpus adds negative/unknown cases without new positive edges. Retrieval and plan-file labels have eight development and four held-out cases, but all are hand-authored from a nine-file synthetic demo. Do not tune against held-out scores. The plan scorer reads gold after generation; the fixture provider reads only the evidence bundle.

Structural validation checks identities, citations, provenance, and relationships. Proposed-file localization is a proxy for change impact, not proof of correct edits. Semantic issue satisfaction, compatibility, ordering, and verification adequacy remain unrated. Offline estimated tokens are `ceil(UTF-8 bytes / 3)` and must not be reported as model usage. A paired live experiment requires a local model, equal evidence coverage, fixed budgets/settings, server-reported usage, and per-case validation; none has run yet.
