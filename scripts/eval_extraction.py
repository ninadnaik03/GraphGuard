"""Score source-backed resolved relationships against reviewed fixture identities."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from graphguard.config import Settings, load_workspace
from graphguard.db import (
    Evidence,
    GraphEdge,
    GraphNode,
    Repository,
    RepositorySnapshot,
    SourceFile,
    UnresolvedReference,
    Workspace,
)
from graphguard.ingestion.indexer import workspace_id
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "fixtures" / "extraction_gold.json"


def metrics(actual: set[tuple[str, str, str]], expected: set[tuple[str, str, str]]) -> dict:
    tp = len(actual & expected)
    fp = len(actual - expected)
    fn = len(expected - actual)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = None if precision is None or recall is None else (
        2 * precision * recall / (precision + recall) if precision + recall else 0.0
    )
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=GOLD)
    parser.add_argument("--result-stem", type=str)
    args = parser.parse_args()
    gold = args.gold.resolve(strict=True)
    labels = json.loads(gold.read_text(encoding="utf-8"))
    scope = set(labels["scope"])
    expected = {(x["relation"], x["source"], x["target"]) for x in labels["positive"]}
    forbidden = {(x["relation"], x["source"], x["target"]) for x in labels["forbidden"]}
    if len(expected) != len(labels["positive"]) or len(forbidden) != len(labels["forbidden"]):
        raise ValueError("Duplicate gold identities")
    if expected & forbidden:
        raise ValueError("Contradictory gold identities")
    settings = Settings()
    config = load_workspace(settings.workspace_config)
    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        workspace = session.get(Workspace, workspace_id(config))
        if workspace is None or workspace.active_snapshot_id is None:
            raise RuntimeError("Run ./scripts/gg.ps1 demo before evaluation")
        snapshot = workspace.active_snapshot_id
        repos = {row.id: row.slug for row in session.scalars(select(Repository))}
        repo_snapshots = {row.id: repos[row.repository_id] for row in session.scalars(
            select(RepositorySnapshot).where(RepositorySnapshot.workspace_snapshot_id == snapshot))}
        files = {row.id: row for row in session.scalars(select(SourceFile).where(
            SourceFile.repository_snapshot_id.in_(repo_snapshots)))}
        nodes = {row.id: row for row in session.scalars(select(GraphNode).where(
            GraphNode.workspace_snapshot_id == snapshot))}
        evidences = {row.id: row for row in session.scalars(select(Evidence).where(
            Evidence.workspace_snapshot_id == snapshot))}

        def identity(node: GraphNode) -> str:
            source = files.get(node.file_id)
            location = f"{repo_snapshots[source.repository_snapshot_id]}:{source.path}" if source else "-"
            return f"{location}|{node.kind}|{node.canonical_name}"

        actual: set[tuple[str, str, str]] = set()
        provenance_failures: list[dict] = []
        for edge in session.scalars(select(GraphEdge).where(GraphEdge.workspace_snapshot_id == snapshot,
                                                           GraphEdge.kind.in_(scope),
                                                           GraphEdge.resolution_status == "resolved")):
            source_node, target_node = nodes.get(edge.source_id), nodes.get(edge.target_id)
            if source_node is None or target_node is None:
                provenance_failures.append({"edge_id": edge.id, "reason": "missing endpoint"})
                continue
            key = (edge.kind, identity(source_node), identity(target_node))
            actual.add(key)
            if not edge.evidence_ids:
                provenance_failures.append({"edge_id": edge.id, "reason": "no evidence"})
            for evidence_id in edge.evidence_ids:
                evidence = evidences.get(evidence_id)
                if evidence is None:
                    provenance_failures.append({"edge_id": edge.id, "reason": "missing evidence"})
                elif evidence.origin_kind == "source":
                    file = files.get(evidence.file_id)
                    if (file is None or hashlib.sha256(file.content).hexdigest() != file.content_hash or
                        evidence.start_line < 1 or evidence.end_line < evidence.start_line or
                        evidence.end_line > file.line_count):
                        provenance_failures.append({"edge_id": edge.id, "reason": "invalid source provenance"})
                elif evidence.origin_kind != "trusted_configuration" or evidence.config_hash != config.digest():
                    provenance_failures.append({"edge_id": edge.id, "reason": "invalid configuration provenance"})
        unresolved = session.scalars(select(UnresolvedReference).where(
            UnresolvedReference.workspace_snapshot_id == snapshot)).all()
    engine.dispose()
    by_relation = {kind: metrics({x for x in actual if x[0] == kind},
                                 {x for x in expected if x[0] == kind}) for kind in sorted(scope)}
    report = {"protocol": "reviewed synthetic fixture, resolved relationships only",
              "corpus": labels["corpus"], "snapshot_id": snapshot,
              "gold_sha256": hashlib.sha256(gold.read_bytes()).hexdigest(),
              "files_indexed": len(files), "expected_count": len(expected), "actual_count": len(actual),
              "forbidden_count": len(forbidden), "forbidden_emitted": [list(x) for x in sorted(actual & forbidden)],
              "overall": metrics(actual, expected), "by_relation": by_relation,
              "missing_expected": [list(x) for x in sorted(expected - actual)],
              "unexpected_actual": [list(x) for x in sorted(actual - expected)],
              "provenance_failures": provenance_failures, "unresolved_count": len(unresolved),
              "unresolved_by_reason": dict(sorted(_counts(row.reason for row in unresolved).items()))}
    destination = ROOT / ".local" / "eval"
    destination.mkdir(parents=True, exist_ok=True)
    stem = args.result_stem or ("extraction_expanded" if len(files) > 9 else "extraction")
    if not stem.replace("_", "").replace("-", "").isalnum():
        raise ValueError("Result stem must be alphanumeric with hyphens or underscores")
    (destination / f"{stem}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (destination / f"{stem}.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=["relation", "tp", "fp", "fn", "precision", "recall", "f1"])
        writer.writeheader()
        for relation, scores in [("overall", report["overall"]), *by_relation.items()]:
            writer.writerow({"relation": relation, **scores})
    print(json.dumps({key: report[key] for key in ("files_indexed", "expected_count", "actual_count",
                                                   "forbidden_emitted", "overall", "provenance_failures",
                                                   "unresolved_count")}, indent=2))


def _counts(values) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[value] += 1
    return counts


if __name__ == "__main__":
    main()
