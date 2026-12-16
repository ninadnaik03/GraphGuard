from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from graphguard.context.select import EvidenceGroup
from graphguard.db import (
    Chunk,
    Evidence,
    GraphEdge,
    GraphNode,
    Repository,
    RepositorySnapshot,
    SourceFile,
    WorkspaceSnapshot,
)
from graphguard.ingestion.snapshot import source_lines
from graphguard.retrieval.rank import tokens

RELATION_KINDS = {"calls_route", "calls", "imports", "reads_table", "writes_table"}


def _render_evidence(
    session: Session, evidence_id: str, snapshot_id: str, *, reference: bool
) -> str:
    evidence = session.get(Evidence, evidence_id)
    if evidence is None or evidence.workspace_snapshot_id != snapshot_id:
        raise ValueError(f"Evidence missing: {evidence_id}")
    if evidence.origin_kind == "trusted_configuration":
        return (
            f"CONFIG {evidence.config_key} -> {evidence.config_value} [hash {evidence.config_hash}]"
        )
    if evidence.origin_kind == "git_history":
        snapshot = session.get(WorkspaceSnapshot, snapshot_id)
        if snapshot is None or evidence.config_hash != snapshot.config_hash:
            raise ValueError(f"History evidence configuration mismatch: {evidence_id}")
        source = session.get(SourceFile, evidence.file_id)
        repo_snapshot = session.get(RepositorySnapshot, source.repository_snapshot_id) if source else None
        repository = session.get(Repository, repo_snapshot.repository_id) if repo_snapshot else None
        if repository is None or repo_snapshot.workspace_snapshot_id != snapshot_id:
            raise ValueError(f"History evidence identity mismatch: {evidence_id}")
        return (f"HISTORY {repository.slug}/{source.path} changed at {evidence.config_value}; "
                "contextual signal only, not a semantic dependency")
    source = session.get(SourceFile, evidence.file_id)
    if source is None or hashlib.sha256(source.content).hexdigest() != source.content_hash:
        raise ValueError(f"Source hash mismatch for evidence: {evidence_id}")
    repo_snapshot = session.get(RepositorySnapshot, source.repository_snapshot_id)
    repository = session.get(Repository, repo_snapshot.repository_id) if repo_snapshot else None
    if repository is None or repo_snapshot.workspace_snapshot_id != snapshot_id:
        raise ValueError(f"Source repository mismatch for evidence: {evidence_id}")
    start, end = evidence.start_line, evidence.end_line
    if reference:
        chunk = session.scalar(
            select(Chunk)
            .where(Chunk.file_id == source.id, Chunk.start_line <= start, Chunk.end_line >= end)
            .order_by((Chunk.end_line - Chunk.start_line).asc(), Chunk.id)
            .limit(1)
        )
        if chunk:
            start, end = chunk.start_line, chunk.end_line
    lines = source_lines(source.content)
    if start < 1 or end > max(1, len(lines)) or start > end:
        raise ValueError(f"Invalid evidence coordinates: {evidence_id}")
    return f"{repository.slug}/{source.path}:{start}-{end}\n" + "\n".join(
        f"{line}: {lines[line - 1] if line <= len(lines) else ''}" for line in range(start, end + 1)
    )


def build_evidence_groups(
    session: Session,
    snapshot_id: str,
    issue: str,
    retrieval_results: dict,
    *,
    max_files: int = 12,
    max_chunks: int = 30,
) -> list[EvidenceGroup]:
    ranked_files = retrieval_results.get("files", [])[:max_files]
    file_ranks = {item["file_id"]: rank for rank, item in enumerate(ranked_files)}
    nodes = session.scalars(
        select(GraphNode).where(GraphNode.workspace_snapshot_id == snapshot_id)
    ).all()
    node_files = {node.id: node.file_id for node in nodes if node.file_id}
    node_names = {node.id: node.canonical_name for node in nodes}
    edges = session.scalars(
        select(GraphEdge).where(
            GraphEdge.workspace_snapshot_id == snapshot_id,
            GraphEdge.kind.in_(RELATION_KINDS),
            GraphEdge.resolution_status == "resolved",
        )
    ).all()
    groups: list[EvidenceGroup] = []
    issue_terms = set(tokens(issue))
    edge_evidence: set[str] = set()
    for edge in sorted(edges, key=lambda item: item.id):
        source_file = node_files.get(edge.source_id)
        target_file = node_files.get(edge.target_id)
        if source_file not in file_ranks or target_file not in file_ranks or not edge.evidence_ids:
            continue
        compact_parts = [
            _render_evidence(session, evidence_id, snapshot_id, reference=False)
            for evidence_id in edge.evidence_ids
        ]
        reference_parts = [
            _render_evidence(session, evidence_id, snapshot_id, reference=True)
            for evidence_id in edge.evidence_ids
        ]
        label = f"RELATION {edge.kind}: {node_names[edge.source_id]} -> {node_names[edge.target_id]}\n"
        compact = label + "\n---\n".join(dict.fromkeys(compact_parts))
        reference = label + "\n---\n".join(dict.fromkeys(reference_parts))
        overlap = issue_terms & set(tokens(compact))
        rank = min(file_ranks[source_file], file_ranks[target_file])
        essential = (
            edge.kind in {"calls_route", "calls", "writes_table"}
            and max(file_ranks[source_file], file_ranks[target_file]) < 8
        )
        groups.append(
            EvidenceGroup(
                edge.id,
                tuple(edge.evidence_ids),
                reference,
                compact,
                (1 + len(overlap)) / (1 + rank),
                frozenset(overlap),
                essential,
            )
        )
        edge_evidence.update(edge.evidence_ids)
    for item in retrieval_results.get("chunks", [])[:max_chunks]:
        chunk = session.get(Chunk, item["chunk_id"])
        if (
            chunk is None
            or chunk.workspace_snapshot_id != snapshot_id
            or chunk.file_id not in file_ranks
        ):
            continue
        if chunk.evidence_id in edge_evidence:
            continue
        rendered = "SOURCE\n" + _render_evidence(session, chunk.evidence_id, snapshot_id, reference=False)
        overlap = issue_terms & set(tokens(rendered))
        groups.append(
            EvidenceGroup(
                chunk.id,
                (chunk.evidence_id,),
                rendered,
                rendered,
                (1 + len(overlap)) / (1 + file_ranks[chunk.file_id]),
                frozenset(overlap),
                False,
            )
        )
    return groups
