# GraphGuard

**Evidence-grounded change planning across local Git repositories.** GraphGuard indexes committed source, resolves a bounded dependency graph, retrieves relevant code, packages it within a context budget, and checks a structured change plan against the exact evidence the planner received. It is an active-development portfolio and open-source project; **P0 acceptance is not complete**.

Ordinary AI coding assistants can suggest plausible files and dependencies without showing how they know. GraphGuard keeps observed source facts separate from proposed edits: each resolved graph edge has provenance, each citation opens indexed source, and a deterministic validator rejects fabricated or out-of-bundle references. Passing those checks means the references are grounded; it does **not** prove the proposed change is complete, correct, or safe.

## What works today

- Revision-pinned, multi-repository ingestion from operator-approved roots. It excludes common secret/generated files, reports dirty worktrees and unsupported patterns, and publishes completed snapshots atomically in PostgreSQL.
- Narrow static extraction for TypeScript/Express, Python/FastAPI, static SQL, direct imports/calls, and configured cross-service HTTP links. Bounded ancestor-only changed-path history is stored as contextual graph associations, not semantic dependencies. Dynamic and ambiguous references remain unresolved. [Exact supported patterns](docs/SUPPORTED_PATTERNS.md).
- Exact identifier lookup, BM25-ranked source chunks, and bounded graph expansion with inspectable reasons and source evidence.
- Reference and compact evidence bundles with reversible aliases, immutable input hashes, explicit omissions, and **estimated** context accounting. A bounded local-model runner allows at most one repair or evidence expansion call.
- Strict plan schema, explicit deterministic fixture provider, opt-in loopback Ollama adapter, persisted planning attempts, and independent claim-level validation.
- Next.js workspace for repository state, retrieval, graph inspection, context comparison, source lines, planning, validation, export, and a real invalid-claim demonstration.

```mermaid
flowchart LR
    A[Committed Git snapshots] --> B[Static extraction]
    B --> C[(PostgreSQL graph and evidence)]
    C --> D[Exact + BM25 + bounded graph retrieval]
    D --> E[Budgeted evidence bundle]
    E --> F[Fixture or local Ollama planner]
    F --> G[Deterministic validator]
    C --> G
    G --> H[Source-linked web workspace]
```

The backend is Python 3.12 with FastAPI, Pydantic, SQLAlchemy, Alembic, SQLGlot, and PostgreSQL. A small TypeScript compiler-API helper handles TS/JS extraction. The frontend uses Next.js, React, Tailwind CSS, and React Flow. Python and npm lockfiles are committed. The [architecture guide](docs/ARCHITECTURE.md) explains snapshot and evidence identity.

![GraphGuard fixture workspace showing ranked files, context inspection, and a source-linked fixture plan](docs/assets/graphguard-workspace.png)

*Captured from the running local fixture workflow; the plan shown is deterministic demo output.*

## Quick start

Verified local workflow: **Windows PowerShell**, Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js/npm, Git, and either Docker or the project-local PostgreSQL download. The latter downloads and verifies an EDB PostgreSQL 17 archive on first run. Linux/macOS setup has not yet been verified end to end; contributors can use the same Python/npm commands and the PostgreSQL Compose service, then set the environment variables below. [Cross-platform setup](docs/ROADMAP.md) is open work.

```powershell
./scripts/gg.ps1 setup          # uv sync, npm ci, committed fixture repositories
./scripts/gg.ps1 db-local-up    # Windows: loopback PostgreSQL at port 54329
# Or: ./scripts/gg.ps1 db-up   # Docker Compose PostgreSQL
./scripts/gg.ps1 demo          # migrations + index the three fixture repositories
./scripts/gg.ps1 dev           # API at http://127.0.0.1:8000
# In a second terminal:
./scripts/gg.ps1 web-dev       # UI at http://127.0.0.1:3000
```

Copy `.env.example` to `.env` only if you need overrides. Its database credential is for **local development only**. `GRAPHGUARD_DATABASE_URL` selects PostgreSQL; `GRAPHGUARD_WORKSPACE_CONFIG` selects the operator-owned workspace file; `GRAPHGUARD_ALLOWED_ORIGINS` controls browser origins. The example registers the generated `checkout-web`, `checkout-api`, and `pricing-service` repositories, service destinations, and SQL namespaces. Browser requests can select registered workspaces but cannot submit arbitrary source paths. Keep real credentials and private repository configuration out of Git.

For Linux/macOS with your own PostgreSQL 17 instance, the equivalent commands after `uv sync --locked` and both `npm ci` installs are `python scripts/generate_fixtures.py`, `alembic upgrade head`, `python scripts/index_demo.py`, `uvicorn graphguard.api:app --host 127.0.0.1 --port 8000`, and `npm run dev --prefix apps/web`. Set `PYTHONPATH=apps/api` and a PostgreSQL URL first. This path is documented for contributors but not yet verified as a supported platform.

## Explore the demo

Open the UI, enter **“Add currency support to checkout”**, retrieve evidence, inspect the web → checkout API → pricing service links and order-storage SQL, then generate a plan with **Fixture/demo provider**. Open cited source and use the invalid-file control to see the actual validator reject it. The fixture planner is intentionally generic; it is not a model and does not solve the currency design. See the [five-minute demo script](docs/DEMO_SCRIPT.md).

The API is documented at [`/docs`](http://127.0.0.1:8000/docs). The main flow is `GET /workspaces`, `POST /workspaces/{id}/index`, `POST /workspaces/{id}/retrieve`, `POST /workspaces/{id}/context-preview`, `POST /workspaces/{id}/plans`, and `GET /plans/{id}`. `POST /workspaces/{id}/plans/validate` checks edited JSON without a model call. Read-only inspection and export also make no model calls.

The local Ollama provider is **opt-in**: install Ollama and a model separately, then select `ollama` and provide its installed model name in the plan request/UI. The adapter accepts only a loopback HTTP endpoint and never silently switches to a hosted service. A real-model experiment has **not** run on the documented machine; no actual model token or quality result is claimed.

## Test and evaluate

```powershell
./scripts/gg.ps1 test-pg              # isolated real PostgreSQL + pytest + TS analyzer + Ruff
./scripts/gg.ps1 web-build            # TypeScript + production Next.js build
# With API and web dev servers running:
./scripts/gg.ps1 web-e2e             # Playwright critical workflow
./scripts/gg.ps1 eval-retrieval
./scripts/gg.ps1 eval-extraction
./scripts/gg.ps1 eval-extraction-expanded
./scripts/gg.ps1 eval-validator
./scripts/gg.ps1 eval-plan-quality
./scripts/gg.ps1 eval-context-equal
./scripts/gg.ps1 eval-context-cases
```

The 12-case synthetic retrieval set has eight development and four held-out issues. The extraction baseline is a regression diagnostic: its gold was authored after graph inspection. Its 11 labeled edges were present in both the nine-file and expanded 13-file corpora, with no labeled forbidden link emitted. On a small validator fixture, five valid claims were accepted and nine invalid claims rejected. All 12 deterministic fixture plans passed structural validation, but mean proposed-file precision was only **0.3333** (development) and **0.3155** (held-out) after history reindexing. This is evidence that citation validity and semantic usefulness differ. A seven-group offline context comparison measured **3,951 reference vs. 2,991 compact estimated tokens**; there were zero model calls. These small, correlated fixtures do not establish real-world accuracy, quality equivalence, or model token savings. [Protocol](docs/EVALUATION.md) · [full results and limits](docs/RESULTS.md).

## Safety, status, and contributing

Ingestion reads committed Git objects and does not import or execute indexed projects. Source comments and issue text are untrusted data. Secret screening is best effort, so operators should review evidence before local-model use; no hosted provider is enabled. Verification commands are suggestions and are not executed by the planner. See [SECURITY.md](SECURITY.md) and the [security model](docs/SECURITY.md).

P0 gaps include cross-file router mounts, independently authored held-out extraction positives, semantic plan review, history-signal ranking evaluation, exact model tokenizer accounting, real Ollama experiments, and broader accessibility/error-state checks. [Current status](docs/BUILD_STATUS.md) · [roadmap](docs/ROADMAP.md) · [documentation index](docs/INDEX.md).

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the concise [AGENTS.md](AGENTS.md) entry point for AI-assisted work. Please use a focused issue and keep new graph relationships source-backed. GraphGuard is available under the [MIT License](LICENSE).
