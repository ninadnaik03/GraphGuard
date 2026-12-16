# Supported patterns

## Current implementation
- Committed `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, and `.sql` UTF-8 Git blobs are stored as source evidence. Symlinks, submodules, binary files, oversized files, known secret/generated paths, and files matched by committed ignore rules are skipped.
- Python AST: top-level function and class declarations; literal FastAPI routes where the receiver is directly assigned `FastAPI()` or `APIRouter()`. Literal `APIRouter(prefix=...)`, same-file mounts, and one named-import cross-file `app.include_router(router, prefix=...)` mount are composed. Dynamic, absent, or multiply mounted prefixes remain unresolved. Direct same-file calls, static local imports, and direct calls through resolved local imports are supported. Namespace/default router imports and re-exports are not resolved.
- TypeScript compiler API: top-level function, class, exported declaration, and function-valued variable extraction; static relative imports and named aliases; literal Express app and router routes; one same-file or named-import cross-file `app.use('/prefix', router)` mount; static `fetch` URLs and literal methods; direct same-file and imported calls. Imported routers must be exported named declarations. Dynamic/multiple router mounts, router re-exports, and computed URLs remain unresolved.
- SQLGlot: PostgreSQL `CREATE TABLE` declarations in `.sql` files and literal `SELECT`, `INSERT`, `UPDATE`, and `DELETE` at recognized `query(...)` or `execute(...)` TypeScript callsites. Table references are scoped to an operator-configured database namespace. Dynamic SQL remains unknown.
- HTTP cross-service links: static `fetch` URLs with an explicitly configured hostname-to-service mapping, matching method, and compatible route template. Missing destinations/routes stay unresolved; multiple compatible routes stay ambiguous.
- Static local import/call resolution is path-scoped; missing or ambiguous targets remain unresolved. Cross-repository relationships currently arise from configured static HTTP links, not guessed same-name symbols.

## Planned P0
General framework base paths, namespace/default router imports and re-exports, bounded Git history (implemented in separate PR #9), broader SQL callsite support, and additional parser coverage. Per-repository parsed/resolved/unresolved counts are reported by indexing jobs.
