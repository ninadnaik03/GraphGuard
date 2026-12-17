"""Score independent plan validation on labeled valid and adversarial claims."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from graphguard.config import Settings, load_workspace
from graphguard.db import (
    Evidence,
    EvidenceBundle,
    GraphEdge,
    GraphNode,
    Repository,
    RepositorySnapshot,
    SourceFile,
    Workspace,
)
from graphguard.ingestion.indexer import workspace_id
from graphguard.planning.schemas import (
    ChangePlan,
    DatabaseFact,
    FileFact,
    RelationshipFact,
    RouteFact,
    SymbolFact,
)
from graphguard.planning.validate import validate_plan
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "fixtures" / "validator_cases.json"


def score(rows: list[dict]) -> dict:
    valid = [row for row in rows if row["expected_valid"]]
    invalid = [row for row in rows if not row["expected_valid"]]
    true_accept = sum(row["observed_valid"] for row in valid)
    true_reject = sum(not row["observed_valid"] for row in invalid)
    return {"valid_cases": len(valid), "invalid_cases": len(invalid),
            "valid_accepted": true_accept, "invalid_rejected": true_reject,
            "invalid_claim_rejection_rate": true_reject / len(invalid) if invalid else None,
            "false_rejection_rate": (len(valid) - true_accept) / len(valid) if valid else None,
            "expected_reason_detected": sum(row["expected_code_present"] for row in invalid)}


def main() -> None:
    labels = json.loads(GOLD.read_text(encoding="utf-8"))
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
        nodes = list(session.scalars(select(GraphNode).where(GraphNode.workspace_snapshot_id == snapshot)))
        edges = list(session.scalars(select(GraphEdge).where(GraphEdge.workspace_snapshot_id == snapshot)))
        evidence = list(session.scalars(select(Evidence).where(Evidence.workspace_snapshot_id == snapshot)))
        aliases = {f"E{i}": item.id for i, item in enumerate(evidence, 1)}
        aliases.update({f"R{i}": item.id for i, item in enumerate(edges, 1)})
        by_evidence = {value: key for key, value in aliases.items() if key.startswith("E")}
        delivered = {"evidence": [{"alias": key, "evidence_refs": []} for key in aliases]}
        rendered = json.dumps(delivered, separators=(",", ":"))
        bundle = EvidenceBundle(id="validator-evaluation", retrieval_run_id="evaluation",
                                workspace_snapshot_id=snapshot, mode="reference", aliases=aliases,
                                evidence_ids=[row.id for row in evidence], rendered_input=rendered,
                                rendered_input_hash=hashlib.sha256(rendered.encode()).hexdigest(), accounting={})
        file_node = next(node for node in nodes if node.kind == "file" and node.evidence_id in by_evidence)
        symbol_node = next(node for node in nodes if node.kind == "function" and node.evidence_id in by_evidence)
        route_node = next(node for node in nodes if node.kind == "route" and node.evidence_id in by_evidence)
        database_node = next(node for node in nodes if node.kind == "database_entity" and node.evidence_id in by_evidence)
        relation = next(edge for edge in edges if edge.kind == "calls_route" and edge.resolution_status == "resolved")

        def location(node: GraphNode) -> tuple[str, str]:
            source = files[node.file_id]
            return repo_snapshots[source.repository_snapshot_id], source.path

        def fact(kind: str):
            if kind == "file":
                repo, path = location(file_node)
                return FileFact(claim_id="F1", repository=repo, path=path,
                                evidence_refs=[by_evidence[file_node.evidence_id]])
            if kind == "symbol":
                repo, path = location(symbol_node)
                return SymbolFact(claim_id="F1", node_id=symbol_node.id, repository=repo, path=path,
                                  evidence_refs=[by_evidence[symbol_node.evidence_id]])
            if kind == "route":
                repo, _ = location(route_node)
                return RouteFact(claim_id="F1", node_id=route_node.id,
                                 service=next(row.service for row in config.repositories if row.slug == repo),
                                 method=route_node.attributes["method"],
                                 path_template=route_node.attributes["path"],
                                 evidence_refs=[by_evidence[route_node.evidence_id]])
            if kind == "database":
                attrs = database_node.attributes
                return DatabaseFact(claim_id="F1", node_id=database_node.id,
                                    database=attrs["database"], schema_name=attrs["schema"],
                                    table=attrs["table"],
                                    evidence_refs=[by_evidence[database_node.evidence_id]])
            if kind == "relationship":
                return RelationshipFact(claim_id="F1", source_node_id=relation.source_id,
                                        target_node_id=relation.target_id, edge_id=relation.id,
                                        relation=relation.kind,
                                        evidence_refs=[by_evidence[item] for item in relation.evidence_ids])
            raise ValueError(f"Unknown case base: {kind}")

        rows = []
        for case in labels["cases"]:
            original = fact(case["base"])
            mutation = case["mutation"]
            changes = {}
            if mutation == "wrong_repository":
                changes = {"repository": next(repo for repo in repo_snapshots.values() if repo != original.repository)}
            elif mutation == "missing_file":
                changes = {"path": "nonexistent/source.ts"}
            elif mutation == "unrelated_evidence":
                changes = {"evidence_refs": [next(by_evidence[item.id] for item in evidence
                    if item.file_id and item.file_id != file_node.file_id)]}
            elif mutation == "out_of_bundle":
                changes = {"evidence_refs": ["E999999"]}
            elif mutation == "missing_symbol":
                changes = {"node_id": "0" * 64}
            elif mutation == "file_node_as_symbol":
                changes = {"node_id": file_node.id, "evidence_refs": [by_evidence[file_node.evidence_id]]}
            elif mutation == "wrong_method":
                changes = {"method": "DELETE"}
            elif mutation == "wrong_service":
                changes = {"service": "unregistered-service"}
            elif mutation == "wrong_namespace":
                changes = {"database": "wrong-database"}
            elif mutation == "fabricated_relationship":
                changes = {"target_node_id": next(node.id for node in nodes
                    if node.id not in {relation.source_id, relation.target_id})}
            claim = original.model_copy(update=changes)
            plan = ChangePlan(workspace_snapshot_id=snapshot, evidence_bundle_id=bundle.id,
                              issue="Validator evaluation", summary="Identity check",
                              facts=[claim], changes=[], verification=[], risks=[], unknowns=[])
            result = validate_plan(session, plan, bundle, config)
            codes = sorted({item["code"] for item in result["findings"]})
            rows.append({"id": case["id"], "expected_valid": case["valid"],
                         "observed_valid": result["valid"], "expected_code": case.get("code"),
                         "expected_code_present": case.get("code") in codes if case.get("code") else None,
                         "observed_codes": codes,
                         "passed": result["valid"] == case["valid"] and
                         (not case.get("code") or case["code"] in codes)})
    engine.dispose()
    report = {"protocol": labels["protocol"], "snapshot_id": snapshot,
              "gold_sha256": hashlib.sha256(GOLD.read_bytes()).hexdigest(),
              "scores": score(rows), "cases": rows}
    destination = ROOT / ".local" / "eval"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "validator.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (destination / "validator.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=["id", "expected_valid", "observed_valid", "expected_code",
                                                     "expected_code_present", "observed_codes", "passed"])
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    print(json.dumps({"scores": report["scores"], "failed_cases": [row for row in rows if not row["passed"]]}, indent=2))
    if any(not row["passed"] for row in rows):
        raise SystemExit("Validator benchmark cases failed; see .local/eval/validator.json")


if __name__ == "__main__":
    main()
