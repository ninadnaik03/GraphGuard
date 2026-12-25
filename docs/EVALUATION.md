# Evaluation protocol

GraphGuard's [measured results](RESULTS.md) are from small synthetic fixtures. Gold labels live under `fixtures/`, outside indexed repositories. Run `./scripts/gg.ps1 db-local-up` and `./scripts/gg.ps1 demo` before the commands below. All deterministic evaluations use PostgreSQL and make zero model calls.

| Command | Unit scored | Output |
| --- | --- | --- |
| `./scripts/gg.ps1 eval-retrieval` | 12 issues, file Recall@5/10/20 and MRR, three retrieval variants | `.local/eval/retrieval.json`, `.csv` |
| `./scripts/gg.ps1 eval-extraction` | 11 labeled resolved edges, three forbidden links, evidence integrity | `.local/eval/extraction.json`, `.csv` |
| `./scripts/gg.ps1 eval-extraction-expanded` | Same edge labels on a separate 13-file committed corpus with four extra decoys | `.local/eval/extraction_expanded.json`, `.csv` |
| `./scripts/gg.ps1 eval-validator` | Five valid and nine adversarial claims; acceptance, rejection, reason codes | `.local/eval/validator.json`, `.csv` |
| `./scripts/gg.ps1 eval-plan-quality` | 12 answerable issues and two unsupported controls, structural validity, file localization, scope and omissions | `.local/eval/plan_quality.json`, `.csv` |
| `./scripts/gg.ps1 eval-context-equal` | One fixed seven-group reference/compact serialization | `.local/eval/context_equal.json` |
| `./scripts/gg.ps1 eval-context-cases` | Twelve fixed-group pairs at a shared 6,000 estimated-token ceiling | `.local/eval/context_cases.json` |

The extraction labels were written after inspecting the baseline graph. They catch regressions but cannot establish independent extraction accuracy. The expanded corpus adds negative/unknown cases without new positive edges. Retrieval and plan-file labels have eight development and four held-out cases, but all are hand-authored from a nine-file synthetic demo. Do not tune against held-out scores. Only the issue, bundle, session and workspace configuration reach the fixture provider. The scorer joins expectations after generation.

Structural validation checks identities, citations, provenance, and relationships. Proposed-file localization is a proxy for change impact, not proof of correct edits. Semantic issue satisfaction, compatibility, ordering, and verification adequacy remain unrated. Offline estimated tokens are `ceil(UTF-8 bytes / 3)` and must not be reported as model usage. A paired live experiment requires a local model, equal evidence coverage, fixed budgets/settings, server-reported usage, and per-case validation; none has run yet.

## Plan scope and blinded review

[Plan expectations](../fixtures/plan_expectations.json) describe one in-place solution on the nine demo files at `1733423`. These synthetic references were authored with Codex after inspecting the source, generic planner and published baseline. The required edits and review prompts were fixed before the comparison. Optional edits were made explicit during scorer review to distinguish caller changes from context such as the stub database adapter. No planner or ranking tuning. The original 8/4 split is retained. The two additional controls belong only to this scorer.

Read `structural_valid` and `unsupported_claims` from the independent validator. File precision and recall still compare proposed paths with **retrieval** relevance (precision zero for no edits on answerable cases). A read-only answer can therefore have zero file recall and match its scope. `scope_matches` checks the following conditions independently of citation validity.

- **Edit** (8) requires modifications to every required path, allows listed optional paths, and rejects other edits and file creations. A relevant file can be useful context without needing edits.
- **Review** (4) requires file or symbol facts covering the requested paths and no edits. `answerable_nonempty` counts the presence of those fact types for reviews and changes for edits. Inspect the explanation separately.
- **Unsupported** (2) requires no edits and a nonblank unknown. A request for more source is optional because missing runtime data may be unavailable in any snapshot. Check the unknown against the labeled gap during review. File metrics and answerable-only fields are null here.

Missing verification and risk flags count the absence of a nonblank command ID or assessment. The demo registers no verification commands. Neither field presence nor path coverage establishes that the proposal works. JSON includes each original plan for review. CSV omits the plan, encodes path lists as JSON, and leaves nulls blank.

### Human rubric

Use all 14 issues. A coordinator randomizes the order, removes provider identifiers (including the demo summary prefix), and hides the variant, split and scores. Two independent reviewers see the issue, plan, cited source and reference expectations. Accept justified alternative solutions. Rate each dimension 0 (wrong or absent), 1 (partial) or 2 (adequate), with a short source-based reason.

| Dimension | What earns 2 |
| --- | --- |
| Satisfaction | Solves the issue, answers the review question or identifies the specific evidence gap without guessing. |
| Edit adequacy and actionability | Specifies necessary changes at concrete boundaries and avoids unrelated work. |
| Ordering | Sequences dependent changes and rollout safely. |
| Compatibility | Addresses the reference risk and calls out unresolved assumptions. |
| Verification | Describes checks with expected outcomes that would detect a failure. |

Leave unreviewed or inapplicable cells null with a reason. Record both ratings, disagreements per jointly rated dimension and any adjudicated resolution separately. Report rated denominators and unresolved differences by split. Never count abstention on an answerable edit request as success.
