from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from sqlalchemy import create_engine, text, update
from sqlalchemy.orm import Session

from graphguard.config import WorkspaceConfig
from graphguard.db import (
    Chunk,
    Evidence,
    GraphEdge,
    GraphNode,
    IngestionJob,
    Repository,
    RepositorySnapshot,
    SourceFile,
    UnresolvedReference,
    Workspace,
    WorkspaceSnapshot,
)
from graphguard.extractors.python import (
    ImportedCall,
    ImportedRouterMount,
    ImportReference,
    extract_python,
)
from graphguard.extractors.sql import extract_sql
from graphguard.extractors.typescript import extract_typescript
from graphguard.graph.http import HttpCall, HttpRoute, resolve_http
from graphguard.graph.imports import resolve_import_path
from graphguard.ingestion.git import is_dirty, revision
from graphguard.ingestion.snapshot import (
    EXTRACTOR_VERSION,
    ScanResult,
    scan_repository,
    source_lines,
    stable_id,
)
from graphguard.retrieval.chunks import chunk_spans
from graphguard.retrieval.rank import tokens


@dataclass(frozen=True)
class PreparedRepository:
    slug: str
    commit: str
    dirty: bool
    scan: ScanResult


def workspace_id(config: WorkspaceConfig) -> str:
    return stable_id("workspace", config.name)


def prepare(
    config: WorkspaceConfig, revisions: dict[str, str] | None = None
) -> list[PreparedRepository]:
    revisions = revisions or {}
    if set(revisions) - {repo.slug for repo in config.repositories}:
        raise ValueError("Unknown repository revision override")
    prepared = []
    for repo in config.repositories:
        commit = revision(repo.path, revisions.get(repo.slug, "HEAD"))
        prepared.append(
            PreparedRepository(
                repo.slug, commit, is_dirty(repo.path), scan_repository(repo, commit)
            )
        )
    return prepared


def publish(
    session: Session, config: WorkspaceConfig, prepared: list[PreparedRepository]
) -> tuple[str, dict]:
    ws_id = workspace_id(config)
    config_hash = config.digest()
    snapshot_id = stable_id(
        "workspace_snapshot",
        ws_id,
        config_hash,
        EXTRACTOR_VERSION,
        *(f"{item.slug}:{item.commit}" for item in sorted(prepared, key=lambda item: item.slug)),
    )
    report: dict = {"repositories": {}, "snapshot_id": snapshot_id, "reused": False}
    existing = session.get(WorkspaceSnapshot, snapshot_id)
    if existing is not None:
        session.execute(
            update(Workspace)
            .where(Workspace.id == ws_id)
            .values(active_snapshot_id=snapshot_id, config_hash=config_hash)
        )
        report["reused"] = True
        report["repositories"] = {
            item.slug: {
                "revision": item.commit,
                "dirty_worktree_excluded": item.dirty,
                "files_indexed": len(item.scan.files),
                "bytes_indexed": item.scan.bytes_indexed,
                "skipped": item.scan.skipped,
            }
            for item in prepared
        }
        return snapshot_id, report
    ws = session.get(Workspace, ws_id)
    if ws is None:
        ws = Workspace(id=ws_id, name=config.name, config_hash=config_hash)
        session.add(ws)
    else:
        ws.config_hash = config_hash
    session.flush()
    session.add(
        WorkspaceSnapshot(
            id=snapshot_id,
            workspace_id=ws_id,
            config_hash=config_hash,
            extractor_version=EXTRACTOR_VERSION,
        )
    )
    session.flush()
    http_calls: list[HttpCall] = []
    http_routes: list[HttpRoute] = []
    http_call_files: dict[str, str] = {}
    http_call_repositories: dict[str, str] = {}
    file_index: dict[tuple[str, str], tuple[str, str]] = {}
    symbol_index: dict[tuple[str, str, str], tuple[str, str, bool]] = {}
    pending_imports: list[tuple[str, str, str, str, str, ImportReference]] = []
    pending_calls: list[tuple[str, str, str, str, ImportedCall]] = []
    pending_router_mounts: list[tuple[str, str, str, str, ImportedRouterMount]] = []
    pending_router_routes: dict[tuple[str, str, str], list[tuple[GraphNode, str]]] = {}
    same_file_mount_evidence_ids: set[str] = set()
    for item in prepared:
        coverage = {
            "files_discovered": len(item.scan.files) + sum(item.scan.skipped.values()),
            "files_parsed": 0,
            "symbols_extracted": 0,
            "relationships_resolved": 0,
            "references_unresolved": 0,
            "references_ambiguous": 0,
            "chunks_indexed": 0,
        }
        repo_config = next(repo for repo in config.repositories if repo.slug == item.slug)
        repo_id = stable_id("repository", ws_id, item.slug)
        repo = session.get(Repository, repo_id)
        if repo is None:
            session.add(
                Repository(
                    id=repo_id,
                    workspace_id=ws_id,
                    slug=item.slug,
                    path=str(repo_config.path),
                    service=repo_config.service,
                )
            )
        else:
            repo.path = str(repo_config.path)
            repo.service = repo_config.service
        session.flush()
        rs_id = stable_id("repository_snapshot", snapshot_id, repo_id)
        sql_entities: dict[tuple[str, str], tuple[str, str]] = {}
        sql_calls: list[tuple[str, str, str, str, str, str]] = []
        database_namespace = config.database_namespaces.get(item.slug)
        session.add(
            RepositorySnapshot(
                id=rs_id,
                workspace_snapshot_id=snapshot_id,
                repository_id=repo_id,
                commit_id=item.commit,
                dirty_at_index=item.dirty,
            )
        )
        session.flush()
        for source in item.scan.files:
            file_id = stable_id("file", snapshot_id, repo_id, item.commit, source.path)
            evidence_id = stable_id(
                "evidence",
                file_id,
                "1",
                str(max(1, source.line_count)),
                "source_file",
                EXTRACTOR_VERSION,
            )
            session.add(
                SourceFile(
                    id=file_id,
                    repository_snapshot_id=rs_id,
                    path=source.path,
                    blob_id=source.blob_id,
                    content_hash=source.content_hash,
                    content=source.content,
                    line_count=source.line_count,
                )
            )
            session.flush()
            session.add(
                Evidence(
                    id=evidence_id,
                    workspace_snapshot_id=snapshot_id,
                    file_id=file_id,
                    start_line=1,
                    end_line=max(1, source.line_count),
                    extractor_rule="source_file",
                    extractor_version=EXTRACTOR_VERSION,
                    origin_kind="source",
                )
            )
            session.flush()
            file_node_id = stable_id("node", file_id, "file", source.path)
            session.add(
                GraphNode(
                    id=file_node_id,
                    workspace_snapshot_id=snapshot_id,
                    file_id=file_id,
                    kind="file",
                    canonical_name=source.path,
                    evidence_id=evidence_id,
                    attributes={},
                )
            )
            session.flush()
            file_index[(item.slug, source.path)] = (file_id, file_node_id)
            for span in chunk_spans(source.content):
                chunk_evidence_id = stable_id(
                    "evidence",
                    file_id,
                    "file_chunk",
                    str(span.start_line),
                    str(span.end_line),
                    EXTRACTOR_VERSION,
                )
                session.add(
                    Evidence(
                        id=chunk_evidence_id,
                        workspace_snapshot_id=snapshot_id,
                        file_id=file_id,
                        start_line=span.start_line,
                        end_line=span.end_line,
                        extractor_rule="file_chunk",
                        extractor_version=EXTRACTOR_VERSION,
                        origin_kind="source",
                    )
                )
                session.flush()
                session.add(
                    Chunk(
                        id=stable_id(
                            "chunk", file_id, "file", str(span.start_line), str(span.end_line)
                        ),
                        workspace_snapshot_id=snapshot_id,
                        file_id=file_id,
                        evidence_id=chunk_evidence_id,
                        repository_id=repo_id,
                        symbol_id=None,
                        content_hash=source.content_hash,
                        source_text=span.source_text,
                        identifiers=sorted(set(tokens(source.path + " " + span.source_text))),
                        parent_scope=None,
                        start_line=span.start_line,
                        end_line=span.end_line,
                        search_text=source.path + " " + span.source_text,
                    )
                )
                coverage["chunks_indexed"] += 1
            if source.path.endswith(".sql") and database_namespace:
                try:
                    references = extract_sql(source.content.decode("utf-8"))
                except ValueError:
                    report["repositories"].setdefault(item.slug, {}).setdefault(
                        "parse_failures", []
                    ).append(source.path)
                    continue
                coverage["files_parsed"] += 1
                for reference in references:
                    if reference.operation != "create_table":
                        continue
                    schema = reference.schema or "public"
                    identity = (schema, reference.table)
                    entity_id = stable_id(
                        "node",
                        file_id,
                        "database_entity",
                        database_namespace,
                        schema,
                        reference.table,
                    )
                    sql_entities[identity] = (entity_id, evidence_id)
                    coverage["symbols_extracted"] += 1
                    session.add(
                        GraphNode(
                            id=entity_id,
                            workspace_snapshot_id=snapshot_id,
                            file_id=file_id,
                            kind="database_entity",
                            canonical_name=f"{database_namespace}.{schema}.{reference.table}",
                            evidence_id=evidence_id,
                            attributes={
                                "database": database_namespace,
                                "schema": schema,
                                "table": reference.table,
                            },
                        )
                    )
                    session.flush()
                    session.add(
                        GraphEdge(
                            id=stable_id("edge", file_node_id, entity_id, "contains"),
                            workspace_snapshot_id=snapshot_id,
                            source_id=file_node_id,
                            target_id=entity_id,
                            kind="contains",
                            resolution_status="observed",
                            extractor_rule="sql_create_table",
                            evidence_ids=[evidence_id],
                        )
                    )
            language = (
                "python"
                if source.path.endswith(".py")
                else "typescript"
                if source.path.endswith((".ts", ".tsx", ".js", ".jsx"))
                else None
            )
            if language:
                try:
                    content_text = source.content.decode("utf-8")
                    extraction = (
                        extract_python(content_text)
                        if language == "python"
                        else extract_typescript(content_text, source.path)
                    )
                except (SyntaxError, ValueError, OSError):
                    report["repositories"].setdefault(item.slug, {}).setdefault(
                        "parse_failures", []
                    ).append(source.path)
                    continue
                coverage["files_parsed"] += 1
                coverage["symbols_extracted"] += len(extraction.nodes)
                coverage["references_unresolved"] += len(extraction.unknowns)
                node_ids = {}
                for node in extraction.nodes:
                    node_id = stable_id("node", file_id, node.key)
                    node_evidence_id = stable_id(
                        "evidence",
                        file_id,
                        str(node.start_line),
                        str(node.end_line),
                        node.key,
                        EXTRACTOR_VERSION,
                    )
                    node_ids[node.key] = node_id
                    session.add(
                        Evidence(
                            id=node_evidence_id,
                            workspace_snapshot_id=snapshot_id,
                            file_id=file_id,
                            start_line=node.start_line,
                            end_line=node.end_line,
                            extractor_rule=f"{language}_{node.kind}",
                            extractor_version=EXTRACTOR_VERSION,
                            origin_kind="source",
                        )
                    )
                    session.flush()
                    graph_node = GraphNode(
                        id=node_id,
                        workspace_snapshot_id=snapshot_id,
                        file_id=file_id,
                        kind=node.kind,
                        canonical_name=node.key,
                        evidence_id=node_evidence_id,
                        attributes=node.attributes,
                    )
                    session.add(graph_node)
                    session.flush()
                    if node.kind == "function":
                        symbol_index[
                            (item.slug, source.path, node.key.removeprefix("function:"))
                        ] = (
                            node_id,
                            node_evidence_id,
                            language == "python" or bool(node.attributes.get("exported")),
                        )
                    if (
                        node.kind in {"function", "class", "route"}
                        and node.end_line - node.start_line < 80
                    ):
                        lines = source_lines(source.content)
                        span_text = "\n".join(lines[node.start_line - 1 : node.end_line])
                        session.add(
                            Chunk(
                                id=stable_id(
                                    "chunk",
                                    file_id,
                                    node_id,
                                    str(node.start_line),
                                    str(node.end_line),
                                ),
                                workspace_snapshot_id=snapshot_id,
                                file_id=file_id,
                                evidence_id=node_evidence_id,
                                repository_id=repo_id,
                                symbol_id=node_id,
                                content_hash=source.content_hash,
                                source_text=span_text,
                                identifiers=sorted(set(tokens(node.key + " " + span_text))),
                                parent_scope=node.key,
                                start_line=node.start_line,
                                end_line=node.end_line,
                                search_text=source.path + " " + node.key + " " + span_text,
                            )
                        )
                        coverage["chunks_indexed"] += 1
                    if node.kind == "http_callsite":
                        http_calls.append(
                            HttpCall(
                                node_id,
                                node_evidence_id,
                                node.attributes["url"],
                                node.attributes["method"],
                            )
                        )
                        http_call_files[node_id] = file_id
                        http_call_repositories[node_id] = item.slug
                    elif node.kind == "route":
                        router = node.attributes.get("router")
                        if router and not node.attributes.get("mounted"):
                            pending_router_routes.setdefault((item.slug, source.path, router), []).append(
                                (graph_node, node_evidence_id)
                            )
                        else:
                            mount_evidence_ids: tuple[str, ...] = ()
                            mount_line = node.attributes.get("mount_line")
                            if mount_line:
                                mount_evidence_id = stable_id(
                                    "evidence", file_id, "router_mount", str(mount_line),
                                    EXTRACTOR_VERSION,
                                )
                                if mount_evidence_id not in same_file_mount_evidence_ids:
                                    same_file_mount_evidence_ids.add(mount_evidence_id)
                                    session.add(Evidence(
                                        id=mount_evidence_id, workspace_snapshot_id=snapshot_id,
                                        file_id=file_id, start_line=mount_line, end_line=mount_line,
                                        extractor_rule=f"{language}_local_router_mount",
                                        extractor_version=EXTRACTOR_VERSION, origin_kind="source",
                                    ))
                                    session.flush()
                                mount_evidence_ids = (mount_evidence_id,)
                            http_routes.append(
                                HttpRoute(node_id, node_evidence_id, repo_config.service,
                                          node.attributes["path"], node.attributes["method"],
                                          mount_evidence_ids)
                            )
                    if node.kind == "sql_callsite" and database_namespace:
                        try:
                            for reference in extract_sql(node.attributes["sql"]):
                                if reference.operation in {"reads_table", "writes_table"}:
                                    sql_calls.append(
                                        (
                                            file_id,
                                            node_id,
                                            node_evidence_id,
                                            reference.schema or "public",
                                            reference.table,
                                            reference.operation,
                                        )
                                    )
                        except ValueError:
                            report["repositories"].setdefault(item.slug, {}).setdefault(
                                "parse_failures", []
                            ).append(f"{source.path}:{node.start_line}")
                    session.add(
                        GraphEdge(
                            id=stable_id("edge", file_node_id, node_id, "contains"),
                            workspace_snapshot_id=snapshot_id,
                            source_id=file_node_id,
                            target_id=node_id,
                            kind="contains",
                            resolution_status="observed",
                            extractor_rule=f"{language}_declaration",
                            evidence_ids=[node_evidence_id],
                        )
                    )
                for edge in extraction.edges:
                    if edge.source_key not in node_ids or edge.target_key not in node_ids:
                        continue
                    edge_evidence_id = stable_id(
                        "evidence",
                        file_id,
                        str(edge.line),
                        str(edge.line),
                        edge.rule,
                        edge.source_key,
                        edge.target_key,
                        EXTRACTOR_VERSION,
                    )
                    session.add(
                        Evidence(
                            id=edge_evidence_id,
                            workspace_snapshot_id=snapshot_id,
                            file_id=file_id,
                            start_line=edge.line,
                            end_line=edge.line,
                            extractor_rule=edge.rule,
                            extractor_version=EXTRACTOR_VERSION,
                            origin_kind="source",
                        )
                    )
                    session.flush()
                    session.add(
                        GraphEdge(
                            id=stable_id(
                                "edge",
                                file_id,
                                edge.source_key,
                                edge.target_key,
                                edge.kind,
                                str(edge.line),
                            ),
                            workspace_snapshot_id=snapshot_id,
                            source_id=node_ids[edge.source_key],
                            target_id=node_ids[edge.target_key],
                            kind=edge.kind,
                            resolution_status="resolved",
                            extractor_rule=edge.rule,
                            evidence_ids=[edge_evidence_id],
                        )
                    )
                    coverage["relationships_resolved"] += 1
                seen_unknowns: set[tuple[str, str, int]] = set()
                for unknown in extraction.unknowns:
                    unknown_key = (unknown.kind, unknown.value, unknown.line)
                    if unknown_key in seen_unknowns:
                        continue
                    seen_unknowns.add(unknown_key)
                    unknown_evidence_id = stable_id(
                        "evidence",
                        file_id,
                        str(unknown.line),
                        str(unknown.line),
                        unknown.kind,
                        unknown.value,
                        EXTRACTOR_VERSION,
                    )
                    session.add(
                        Evidence(
                            id=unknown_evidence_id,
                            workspace_snapshot_id=snapshot_id,
                            file_id=file_id,
                            start_line=unknown.line,
                            end_line=unknown.line,
                            extractor_rule=f"{language}_unknown",
                            extractor_version=EXTRACTOR_VERSION,
                            origin_kind="source",
                        )
                    )
                    session.flush()
                    session.add(
                        UnresolvedReference(
                            id=stable_id(
                                "unknown", file_id, unknown.kind, unknown.value, str(unknown.line)
                            ),
                            workspace_snapshot_id=snapshot_id,
                            file_id=file_id,
                            kind=unknown.kind,
                            value=unknown.value,
                            reason=unknown.reason,
                            evidence_id=unknown_evidence_id,
                        )
                    )
                pending_imports.extend(
                    (item.slug, source.path, file_id, file_node_id, language, reference)
                    for reference in extraction.imports
                )
                pending_calls.extend(
                    (item.slug, source.path, file_id, node_ids[call.source_key], call)
                    for call in extraction.imported_calls
                    if call.source_key in node_ids
                )
                pending_router_mounts.extend(
                    (item.slug, source.path, file_id, language, mount)
                    for mount in extraction.imported_router_mounts
                )
        for call_file_id, call_id, call_evidence_id, schema, table, operation in sql_calls:
            target = sql_entities.get((schema, table))
            if target:
                target_id, schema_evidence_id = target
                session.add(
                    GraphEdge(
                        id=stable_id("edge", call_id, target_id, operation),
                        workspace_snapshot_id=snapshot_id,
                        source_id=call_id,
                        target_id=target_id,
                        kind=operation,
                        resolution_status="resolved",
                        extractor_rule="literal_sql_table",
                        evidence_ids=[call_evidence_id, schema_evidence_id],
                    )
                )
                coverage["relationships_resolved"] += 1
            else:
                session.add(
                    UnresolvedReference(
                        id=stable_id("unknown", call_id, schema, table, operation),
                        workspace_snapshot_id=snapshot_id,
                        file_id=call_file_id,
                        kind="sql_table",
                        value=f"{database_namespace}.{schema}.{table}",
                        reason="schema_not_found",
                        evidence_id=call_evidence_id,
                    )
                )
                coverage["references_unresolved"] += 1
        report["repositories"][item.slug] = {
            **report["repositories"].get(item.slug, {}),
            "revision": item.commit,
            "dirty_worktree_excluded": item.dirty,
            "files_indexed": len(item.scan.files),
            "bytes_indexed": item.scan.bytes_indexed,
            "skipped": item.scan.skipped,
            "coverage": {
                **coverage,
                "parse_failures": len(
                    report["repositories"].get(item.slug, {}).get("parse_failures", [])
                ),
            },
        }
    resolved_imports: dict[tuple[str, str, str], tuple[str, str | None, str]] = {}
    for slug, path, file_id, file_node_id, language, reference in pending_imports:
        available = {
            candidate_path
            for candidate_slug, candidate_path in file_index
            if candidate_slug == slug
        }
        target_path, reason = resolve_import_path(path, reference.module, language, available)
        import_evidence_id = stable_id(
            "evidence",
            file_id,
            "import",
            reference.module,
            reference.imported_name or "",
            reference.alias,
            str(reference.line),
            EXTRACTOR_VERSION,
        )
        session.add(
            Evidence(
                id=import_evidence_id,
                workspace_snapshot_id=snapshot_id,
                file_id=file_id,
                start_line=reference.line,
                end_line=reference.line,
                extractor_rule=f"{language}_import",
                extractor_version=EXTRACTOR_VERSION,
                origin_kind="source",
            )
        )
        session.flush()
        if target_path:
            target_file_node_id = file_index[(slug, target_path)][1]
            session.add(
                GraphEdge(
                    id=stable_id(
                        "edge",
                        snapshot_id,
                        file_node_id,
                        target_file_node_id,
                        "imports",
                        reference.alias,
                    ),
                    workspace_snapshot_id=snapshot_id,
                    source_id=file_node_id,
                    target_id=target_file_node_id,
                    kind="imports",
                    resolution_status="resolved",
                    extractor_rule=f"{language}_relative_import",
                    evidence_ids=[import_evidence_id],
                )
            )
            report["repositories"][slug]["coverage"]["relationships_resolved"] += 1
            if reference.alias:
                resolved_imports[(slug, path, reference.alias)] = (
                    target_path,
                    reference.imported_name,
                    import_evidence_id,
                )
        else:
            session.add(
                UnresolvedReference(
                    id=stable_id(
                        "unknown",
                        file_id,
                        "import",
                        reference.module,
                        reference.alias,
                        str(reference.line),
                    ),
                    workspace_snapshot_id=snapshot_id,
                    file_id=file_id,
                    kind="import",
                    value=reference.module,
                    reason=reason,
                    evidence_id=import_evidence_id,
                )
            )
            report["repositories"][slug]["coverage"]["references_unresolved"] += 1
    resolved_router_mounts: dict[tuple[str, str, str], list[tuple[str, str, str]]] = {}
    for slug, path, file_id, language, mount in pending_router_mounts:
        imported = resolved_imports.get((slug, path, mount.alias))
        mount_evidence_id = stable_id(
            "evidence", file_id, "router_mount", mount.alias, str(mount.line), EXTRACTOR_VERSION
        )
        session.add(Evidence(
            id=mount_evidence_id, workspace_snapshot_id=snapshot_id, file_id=file_id,
            start_line=mount.line, end_line=mount.line,
            extractor_rule=f"{language}_imported_router_mount",
            extractor_version=EXTRACTOR_VERSION, origin_kind="source",
        ))
        session.flush()
        routes = pending_router_routes.get((slug, imported[0], imported[1])) if imported and imported[1] else None
        if routes and mount.prefix is not None and all(
            node.attributes.get("router_exported", True) for node, _ in routes
        ):
            resolved_router_mounts.setdefault((slug, imported[0], imported[1]), []).append(
                (mount.prefix, mount_evidence_id, imported[2])
            )
        else:
            session.add(UnresolvedReference(
                id=stable_id("unknown", file_id, "router_mount", mount.alias, str(mount.line)),
                workspace_snapshot_id=snapshot_id, file_id=file_id, kind="route",
                value=mount.alias, reason="unresolved_or_dynamic_router_mount",
                evidence_id=mount_evidence_id,
            ))
            report["repositories"][slug]["coverage"]["references_unresolved"] += 1
    for (slug, path, router), routes in pending_router_routes.items():
        mounts = resolved_router_mounts.get((slug, path, router), [])
        if len(mounts) != 1:
            reason = "ambiguous_router_mount" if mounts else "unmounted_router"
            for graph_node, route_evidence_id in routes:
                session.add(UnresolvedReference(
                    id=stable_id("unknown", graph_node.id, reason),
                    workspace_snapshot_id=snapshot_id, file_id=graph_node.file_id,
                    kind="route", value=router, reason=reason,
                    evidence_id=route_evidence_id,
                ))
                report["repositories"][slug]["coverage"][
                    "references_ambiguous" if mounts else "references_unresolved"
                ] += 1
            continue
        prefix, mount_evidence_id, import_evidence_id = mounts[0]
        service = next(repo.service for repo in config.repositories if repo.slug == slug)
        for graph_node, route_evidence_id in routes:
            attributes = dict(graph_node.attributes)
            attributes["path"] = (
                f"{prefix.rstrip('/')}/{attributes['path'].lstrip('/')}" if prefix else attributes["path"]
            )
            attributes["mounted"] = True
            graph_node.attributes = attributes
            http_routes.append(HttpRoute(
                graph_node.id, route_evidence_id, service, attributes["path"],
                attributes["method"], (mount_evidence_id, import_evidence_id),
            ))
    for slug, path, file_id, source_node_id, call in pending_calls:
        call_evidence_id = stable_id(
            "evidence",
            file_id,
            "imported_call",
            call.alias,
            call.member or "",
            str(call.line),
            EXTRACTOR_VERSION,
        )
        session.add(
            Evidence(
                id=call_evidence_id,
                workspace_snapshot_id=snapshot_id,
                file_id=file_id,
                start_line=call.line,
                end_line=call.line,
                extractor_rule="imported_direct_call",
                extractor_version=EXTRACTOR_VERSION,
                origin_kind="source",
            )
        )
        session.flush()
        imported = resolved_imports.get((slug, path, call.alias))
        target_name = (
            call.member
            if imported and imported[1] is None
            else imported[1]
            if imported and call.member is None
            else None
        )
        target = (
            symbol_index.get((slug, imported[0], target_name)) if imported and target_name else None
        )
        if target and target[2]:
            session.add(
                GraphEdge(
                    id=stable_id(
                        "edge", snapshot_id, source_node_id, target[0], "calls", str(call.line)
                    ),
                    workspace_snapshot_id=snapshot_id,
                    source_id=source_node_id,
                    target_id=target[0],
                    kind="calls",
                    resolution_status="resolved",
                    extractor_rule="imported_direct_call",
                    evidence_ids=[call_evidence_id, imported[2], target[1]],
                )
            )
            report["repositories"][slug]["coverage"]["relationships_resolved"] += 1
        else:
            reason = "import_unresolved" if imported is None else "symbol_not_exported_or_not_found"
            session.add(
                UnresolvedReference(
                    id=stable_id(
                        "unknown",
                        file_id,
                        "imported_call",
                        call.alias,
                        call.member or "",
                        str(call.line),
                    ),
                    workspace_snapshot_id=snapshot_id,
                    file_id=file_id,
                    kind="call",
                    value=f"{call.alias}.{call.member}" if call.member else call.alias,
                    reason=reason,
                    evidence_id=call_evidence_id,
                )
            )
            report["repositories"][slug]["coverage"]["references_unresolved"] += 1
    mapping_evidence_ids: set[str] = set()
    for match in resolve_http(http_calls, http_routes, config.service_destinations):
        if match.status == "resolved" and match.route and match.destination_key:
            destination = config.service_destinations[match.destination_key]
            mapping_evidence_id = stable_id(
                "evidence", snapshot_id, "service_destination", match.destination_key, destination
            )
            if mapping_evidence_id not in mapping_evidence_ids:
                mapping_evidence_ids.add(mapping_evidence_id)
                session.add(
                    Evidence(
                        id=mapping_evidence_id,
                        workspace_snapshot_id=snapshot_id,
                        file_id=None,
                        start_line=1,
                        end_line=1,
                        extractor_rule="service_destination",
                        extractor_version=EXTRACTOR_VERSION,
                        origin_kind="trusted_configuration",
                        config_hash=config_hash,
                        config_key=match.destination_key,
                        config_value=destination,
                    )
                )
            session.add(
                GraphEdge(
                    id=stable_id(
                        "edge", snapshot_id, match.call.node_id, match.route.node_id, "calls_route"
                    ),
                    workspace_snapshot_id=snapshot_id,
                    source_id=match.call.node_id,
                    target_id=match.route.node_id,
                    kind="calls_route",
                    resolution_status="resolved",
                    extractor_rule="configured_http_match",
                    evidence_ids=[
                        match.call.evidence_id,
                        mapping_evidence_id,
                        match.route.evidence_id,
                        *match.route.mount_evidence_ids,
                    ],
                )
            )
            report["repositories"][http_call_repositories[match.call.node_id]]["coverage"][
                "relationships_resolved"
            ] += 1
        else:
            session.add(
                UnresolvedReference(
                    id=stable_id("unknown", snapshot_id, match.call.node_id, match.reason),
                    workspace_snapshot_id=snapshot_id,
                    file_id=http_call_files[match.call.node_id],
                    kind="http_call",
                    value=match.call.url,
                    reason=match.reason,
                    evidence_id=match.call.evidence_id,
                )
            )
            key = "references_ambiguous" if match.status == "ambiguous" else "references_unresolved"
            report["repositories"][http_call_repositories[match.call.node_id]]["coverage"][key] += 1
    session.flush()
    ws.active_snapshot_id = snapshot_id
    return snapshot_id, report


def run_job(
    database_url: str, config: WorkspaceConfig, job_id: str, revisions: dict[str, str] | None = None
) -> None:
    engine = create_engine(database_url)
    started = perf_counter()
    with Session(engine) as session, session.begin():
        job = session.get(IngestionJob, job_id)
        if job is None:
            raise ValueError("Job not found")
        job.state = "running"
    try:
        prepared = prepare(config, revisions)
        with Session(engine) as session, session.begin():
            lock_key = int(workspace_id(config)[:16], 16)
            if lock_key >= 1 << 63:
                lock_key -= 1 << 64
            session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
            snapshot_id, report = publish(session, config, prepared)
            job = session.get(IngestionJob, job_id)
            job.state = "succeeded"
            job.snapshot_id = snapshot_id
            report["indexing_duration_ms"] = round((perf_counter() - started) * 1000, 3)
            job.report = report
    except Exception as exc:
        with Session(engine) as session, session.begin():
            job = session.get(IngestionJob, job_id)
            job.state = "failed"
            job.error = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        engine.dispose()


def active_snapshot(session: Session, ws_id: str) -> WorkspaceSnapshot | None:
    ws = session.get(Workspace, ws_id)
    return (
        session.get(WorkspaceSnapshot, ws.active_snapshot_id)
        if ws and ws.active_snapshot_id
        else None
    )
