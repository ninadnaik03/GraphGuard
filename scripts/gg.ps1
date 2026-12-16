param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('setup', 'db-up', 'db-local-up', 'db-local-stop', 'migrate', 'demo', 'dev', 'web-dev', 'web-build', 'web-e2e', 'test', 'test-pg', 'eval-context', 'eval-context-equal', 'eval-context-cases', 'eval-retrieval', 'eval-extraction', 'eval-extraction-expanded', 'eval-extraction-heldout', 'eval-validator', 'eval-plan-quality')]
    [string]$Task
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
$env:PYTHONPATH = (Join-Path $root 'apps/api')

switch ($Task) {
    'setup' {
        uv sync --locked
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm ci --prefix packages/ts-analyzer
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm ci --prefix apps/web --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        uv run python scripts/generate_fixtures.py
    }
    'db-up' { docker compose up -d postgres }
    'db-local-up' { & ./scripts/pg-local.ps1 start }
    'db-local-stop' { & ./scripts/pg-local.ps1 stop }
    'migrate' { uv run alembic upgrade head }
    'demo' {
        uv run python scripts/generate_fixtures.py
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        uv run alembic upgrade head
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        uv run python scripts/index_demo.py
    }
    'dev' { uv run uvicorn graphguard.api:app --host 127.0.0.1 --port 8000 --reload }
    'web-dev' {
        $env:NEXT_TEST_WASM_DIR = (Resolve-Path 'apps/web/node_modules/@next/swc-wasm-nodejs').Path
        npm run dev --prefix apps/web
    }
    'web-build' {
        $env:NEXT_TEST_WASM_DIR = (Resolve-Path 'apps/web/node_modules/@next/swc-wasm-nodejs').Path
        npm run typecheck --prefix apps/web
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        npm run build --prefix apps/web
    }
    'web-e2e' { npm run test:e2e --prefix apps/web }
    'test' {
        uv run pytest -q
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        node packages/ts-analyzer/test.cjs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        uv run ruff check apps/api scripts tests
    }
    'test-pg' {
        if (-not $env:GRAPHGUARD_TEST_DATABASE_URL) {
            $env:GRAPHGUARD_TEST_DATABASE_URL = 'postgresql+psycopg://graphguard:graphguard_local@127.0.0.1:54329/graphguard'
        }
        uv run pytest -q
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        node packages/ts-analyzer/test.cjs
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        uv run ruff check apps/api scripts tests migrations
    }
    'eval-context' { uv run python scripts/context_preview.py }
    'eval-context-equal' { uv run python scripts/eval_context_equal.py }
    'eval-context-cases' { uv run python scripts/eval_context_cases.py }
    'eval-retrieval' { uv run python scripts/eval_retrieval.py }
    'eval-extraction' { uv run python scripts/eval_extraction.py }
    'eval-extraction-expanded' {
        uv run python scripts/generate_eval_corpus.py
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $env:GRAPHGUARD_WORKSPACE_CONFIG = '.local/eval/workspace.json'
        try {
            uv run python scripts/index_demo.py
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            uv run python scripts/eval_extraction.py
        } finally {
            Remove-Item Env:GRAPHGUARD_WORKSPACE_CONFIG -ErrorAction SilentlyContinue
        }
    }
    'eval-extraction-heldout' {
        uv run python scripts/generate_heldout_corpus.py
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $env:GRAPHGUARD_WORKSPACE_CONFIG = '.local/eval/heldout/workspace.json'
        try {
            uv run python scripts/index_demo.py
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            uv run python scripts/eval_extraction.py --gold fixtures/heldout/gold.json --result-stem extraction_heldout
        } finally {
            Remove-Item Env:GRAPHGUARD_WORKSPACE_CONFIG -ErrorAction SilentlyContinue
        }
    }
    'eval-validator' { uv run python scripts/eval_validator.py }
    'eval-plan-quality' { uv run python scripts/eval_plan_quality.py }
}
exit $LASTEXITCODE
