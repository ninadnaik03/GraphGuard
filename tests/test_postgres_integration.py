"""Real PostgreSQL integration. Set GRAPHGUARD_TEST_DATABASE_URL to run."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from graphguard import api
from graphguard.config import load_workspace
from graphguard.db import (
    Chunk,
    Evidence,
    EvidenceBundle,
    GraphEdge,
    GraphNode,
    IngestionJob,
    PlanningRun,
    Repository,
    RepositorySnapshot,
    SourceFile,
    Workspace,
    WorkspaceSnapshot,
)
from graphguard.ingestion.git import GitError
from graphguard.ingestion.indexer import run_job, workspace_id
from graphguard.planning.expand import expand_compact_plan
from graphguard.planning.providers import ProviderOutputError, ProviderResult
from graphguard.planning.schemas import CompactPlan, Unknown
from graphguard.planning.validate import validate_plan
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def postgres_url():
    configured = os.environ.get("GRAPHGUARD_TEST_DATABASE_URL")
    if not configured:
        pytest.skip("Set GRAPHGUARD_TEST_DATABASE_URL for real PostgreSQL integration")
    base = make_url(configured)
    name = f"graphguard_test_{uuid4().hex[:12]}"
    admin_url = base.set(database="postgres", drivername="postgresql").render_as_string(
        hide_password=False
    )
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(f"CREATE DATABASE {name}")
    test_url = base.set(database=name).render_as_string(hide_password=False)
    previous = os.environ.get("GRAPHGUARD_DATABASE_URL")
    os.environ["GRAPHGUARD_DATABASE_URL"] = test_url
    try:
        command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
        yield test_url
    finally:
        if previous is None:
            os.environ.pop("GRAPHGUARD_DATABASE_URL", None)
        else:
            os.environ["GRAPHGUARD_DATABASE_URL"] = previous
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,)
            )
            connection.execute(f"DROP DATABASE {name}")


@pytest.fixture(scope="module")
def demo_workspace(tmp_path_factory):
    root = tmp_path_factory.mktemp("graphguard_repos")
    repos = root / "repos"
    repos.mkdir()
    entries = []
    for template in sorted((ROOT / "fixtures" / "templates").iterdir()):
        if not template.is_dir():
            continue
        destination = repos / template.name
        shutil.copytree(template, destination)
        git(destination, "init", "-b", "main")
        git(destination, "add", ".")
        git(
            destination,
            "-c",
            "user.name=GraphGuard Test",
            "-c",
            "user.email=test@graphguard.invalid",
            "commit",
            "-m",
            "Fixture",
        )
        entries.append(
            {"slug": template.name, "path": f"repos/{template.name}", "service": template.name}
        )
    path = root / "workspace.json"
    path.write_text(
        json.dumps(
            {
                "name": f"Integration {uuid4().hex}",
                "allowed_roots": ["repos"],
                "repositories": entries,
                "service_destinations": {
                    "checkout-api.local": "checkout-api",
                    "pricing-service.local": "pricing-service",
                },
                "database_namespaces": {"checkout-api": "checkout", "pricing-service": "pricing"},
                "verification_commands": [],
            }
        ),
        encoding="utf-8",
    )
    return path, load_workspace(path)


def create_job(url: str, config) -> str:
    job_id = uuid4().hex
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        ws_id = workspace_id(config)
        if session.get(Workspace, ws_id) is None:
            session.add(Workspace(id=ws_id, name=config.name, config_hash=config.digest()))
            session.flush()
        session.add(IngestionJob(id=job_id, workspace_id=ws_id, state="queued", report={}))
    engine.dispose()
    return job_id


def count(session: Session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_migration_ingestion_api_and_isolation(postgres_url, demo_workspace, monkeypatch):
    path, config = demo_workspace
    engine = create_engine(postgres_url)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0004"
    job_id = create_job(postgres_url, config)
    run_job(postgres_url, config, job_id)
    with Session(engine) as session:
        job = session.get(IngestionJob, job_id)
        assert job.state == "succeeded"
        assert job.report["indexing_duration_ms"] > 0
        assert job.report["repositories"]["checkout-api"]["coverage"]["files_parsed"] == 4
        assert job.report["repositories"].keys() == {
            "checkout-api",
            "checkout-web",
            "pricing-service",
        }
        assert count(session, RepositorySnapshot) == 3
        assert count(session, SourceFile) == 9
        assert count(session, Chunk) >= 9
        assert all(
            chunk.content_hash == session.get(SourceFile, chunk.file_id).content_hash
            for chunk in session.scalars(select(Chunk))
        )
        assert count(session, GraphNode) > 9
        assert count(session, GraphEdge) > 9
        first_snapshot = session.get(Workspace, workspace_id(config)).active_snapshot_id
        assert first_snapshot == job.snapshot_id
        for edge in session.scalars(select(GraphEdge)):
            assert edge.evidence_ids
            assert all(
                session.get(Evidence, evidence_id) is not None for evidence_id in edge.evidence_ids
            )
        http_edges = session.scalars(select(GraphEdge).where(GraphEdge.kind == "calls_route")).all()
        assert len(http_edges) >= 2
        assert all(len(edge.evidence_ids) == 3 for edge in http_edges)
        assert any(
            session.get(Evidence, edge.evidence_ids[1]).origin_kind == "trusted_configuration"
            for edge in http_edges
        )
        cross_file_calls = [
            edge
            for edge in session.scalars(select(GraphEdge).where(GraphEdge.kind == "calls"))
            if session.get(GraphNode, edge.source_id).file_id
            != session.get(GraphNode, edge.target_id).file_id
        ]
        assert len(cross_file_calls) >= 2
        assert all(len(edge.evidence_ids) == 3 for edge in cross_file_calls)
        assert count(session, GraphEdge) > 12
        sql_edge = session.scalar(select(GraphEdge).where(GraphEdge.kind == "writes_table"))
        assert sql_edge is not None
        target = session.get(GraphNode, sql_edge.target_id)
        assert target.attributes["database"] == "checkout"
        pricing_entities = session.scalars(
            select(GraphNode).where(GraphNode.kind == "database_entity")
        ).all()
        assert {node.attributes["database"] for node in pricing_entities} == {"checkout", "pricing"}
        evidence_id = http_edges[0].evidence_ids[0]

    repeat_job = create_job(postgres_url, config)
    run_job(postgres_url, config, repeat_job)
    with Session(engine) as session:
        assert session.get(IngestionJob, repeat_job).report["reused"] is True
        assert count(session, WorkspaceSnapshot) == 1
        assert session.get(Workspace, workspace_id(config)).active_snapshot_id == first_snapshot

    monkeypatch.setattr(api.settings, "workspace_config", path)
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "RETRIEVAL_CACHE", path.parent / "retrieval_cache")
    with TestClient(api.app) as client:
        freshness = client.get(f"/workspaces/{workspace_id(config)}/freshness")
        assert freshness.status_code == 200
        assert freshness.json()["snapshot_current"] is True
        response = client.get(f"/evidence/{evidence_id}")
        assert response.status_code == 200
        assert response.json()["lines"]
        response = client.post(
            f"/workspaces/{workspace_id(config)}/retrieve",
            json={"issue": "Add currency support to checkout"},
        )
        assert response.status_code == 200
        assert response.json()["files"]
        assert response.json()["chunks"]
        assert response.json()["cache_status"] == "built"
        assert response.json()["model_calls"] == 0
        warm = client.post(
            f"/workspaces/{workspace_id(config)}/retrieve",
            json={"issue": "Add currency support to checkout"},
        )
        assert warm.status_code == 200
        assert warm.json()["cache_status"] == "disk_hit"
        assert warm.json()["files"] == response.json()["files"]
        preview = client.post(
            f"/workspaces/{workspace_id(config)}/context-preview",
            json={
                "retrieval_run_id": response.json()["retrieval_run_id"],
                "issue": "Add currency support to checkout",
                "mode": "compact",
            },
        )
        assert preview.status_code == 200, preview.text
        bundle_id = preview.json()["bundle_id"]
        assert preview.json()["accounting"]["model_calls"] == 0
        assert preview.json()["accounting"]["selected_groups"]
        assert client.get(f"/bundles/{bundle_id}").json()["rendered_input_hash"] == session_hash(
            preview.json()["rendered_input"]
        )
        with Session(engine) as session:
            assert session.get(EvidenceBundle, bundle_id).workspace_snapshot_id == first_snapshot
        planned = client.post(
            f"/workspaces/{workspace_id(config)}/plans",
            json={"bundle_id": bundle_id, "provider": "fixture"},
        )
        assert planned.status_code == 200, planned.text
        assert planned.json()["validation"]["valid"] is True, planned.json()["validation"]
        assert planned.json()["validation"]["semantic_review_required"] is True
        assert planned.json()["usage"]["model_calls"] == 0
        assert client.get(f"/plans/{planned.json()['plan_id']}").status_code == 200
        valid_plan = planned.json()["plan"]
        with Session(engine) as session:
            first_evidence_alias = next(
                key for key, value in preview.json()["aliases"].items()
                if key.startswith("E") and session.get(Evidence, value).file_id is not None
            )
        compact_candidate = CompactPlan.model_validate({
            "summary": "Check cited source",
            "facts": [{"kind": "file", "claim_id": "F1", "evidence_refs": [first_evidence_alias]}],
            "changes": [{"kind": "modify_file", "claim_id": "C1", "file_fact_id": "F1",
                         "action": "Review behavior", "rationale": "Cited source", "supporting_fact_ids": ["F1"],
                         "order": 1}],
            "verification": [], "risks": [], "unknowns": [],
        })
        with Session(engine) as session:
            expanded = expand_compact_plan(compact_candidate, "Add currency support to checkout",
                                           session.get(EvidenceBundle, bundle_id), session)
            assert validate_plan(session, expanded, session.get(EvidenceBundle, bundle_id), config)["valid"]
            assert expanded.facts[0].repository in {repo.slug for repo in config.repositories}
            invalid_alias = compact_candidate.model_copy(deep=True)
            invalid_alias.facts[0].evidence_refs = ["E999999"]
            with pytest.raises(ValueError, match="Invalid file evidence alias"):
                expand_compact_plan(invalid_alias, "Add currency support to checkout",
                                    session.get(EvidenceBundle, bundle_id), session)
        class MockLocalPlanner:
            def __init__(self, model: str):
                assert model == "test-local"

            def generate(self, rendered_input: str) -> ProviderResult:
                assert rendered_input == preview.json()["rendered_input"]
                return ProviderResult(compact_candidate, "Mock local model",
                                      {"input_tokens": 100, "output_tokens": 20,
                                       "total_tokens": 120, "model_calls": 1},
                                      compact_candidate.model_dump_json())

        monkeypatch.setattr(api, "OllamaPlanner", MockLocalPlanner)
        local_plan = client.post(
            f"/workspaces/{workspace_id(config)}/plans",
            json={"bundle_id": bundle_id, "provider": "ollama", "model": "test-local"},
        )
        assert local_plan.status_code == 200, local_plan.text
        assert local_plan.json()["validation"]["valid"] is True
        assert local_plan.json()["plan"]["facts"][0]["repository"] == expanded.facts[0].repository
        assert local_plan.json()["usage"]["total_tokens"] == 120
        with Session(engine) as session:
            run = session.get(PlanningRun, local_plan.json()["planning_run_id"])
            assert run.status == "succeeded" and len(run.attempts) == 1

        invalid_first = compact_candidate.model_copy(deep=True)
        invalid_first.facts[0].evidence_refs = ["E999999"]

        class RepairPlanner:
            calls = 0

            def __init__(self, model: str):
                assert model == "test-repair"

            def generate(self, rendered_input: str) -> ProviderResult:
                self.calls += 1
                if self.calls == 2:
                    assert "relevant_evidence" in rendered_input
                candidate = invalid_first if self.calls == 1 else compact_candidate
                return ProviderResult(candidate, "Mock local model",
                                      {"input_tokens": 100, "output_tokens": 20,
                                       "total_tokens": 120, "model_calls": 1},
                                      candidate.model_dump_json())

        monkeypatch.setattr(api, "OllamaPlanner", RepairPlanner)
        repaired = client.post(
            f"/workspaces/{workspace_id(config)}/plans",
            json={"bundle_id": bundle_id, "provider": "ollama", "model": "test-repair"},
        )
        assert repaired.status_code == 200, repaired.text
        assert repaired.json()["validation"]["valid"] is True
        assert repaired.json()["usage"]["model_calls"] == 2
        assert repaired.json()["usage"]["total_tokens"] == 240
        assert len(client.get(f"/planning-runs/{repaired.json()['planning_run_id']}").json()["attempts"]) == 2

        requesting_more = compact_candidate.model_copy(deep=True)
        requesting_more.unknowns.append(Unknown(
            claim_id="U2", description="More source may clarify this change", needs_more_evidence=True,
        ))

        class ExpandingPlanner:
            calls = 0

            def __init__(self, model: str):
                assert model == "test-expansion"

            def generate(self, rendered_input: str) -> ProviderResult:
                self.calls += 1
                if self.calls == 2:
                    assert len(json.loads(rendered_input)["evidence"]) > len(json.loads(preview.json()["rendered_input"])["evidence"])
                candidate = requesting_more if self.calls == 1 else compact_candidate
                return ProviderResult(candidate, "Mock local model",
                                      {"input_tokens": 100, "output_tokens": 20,
                                       "total_tokens": 120, "model_calls": 1},
                                      candidate.model_dump_json())

        monkeypatch.setattr(api, "OllamaPlanner", ExpandingPlanner)
        expanded_plan = client.post(
            f"/workspaces/{workspace_id(config)}/plans",
            json={"bundle_id": bundle_id, "provider": "ollama", "model": "test-expansion"},
        )
        assert expanded_plan.status_code == 200, expanded_plan.text
        assert expanded_plan.json()["planning_status"] == "succeeded"
        assert expanded_plan.json()["plan"]["evidence_bundle_id"] != bundle_id
        expanded_run = client.get(f"/planning-runs/{expanded_plan.json()['planning_run_id']}").json()
        assert [attempt["kind"] for attempt in expanded_run["attempts"]] == ["generation", "expansion"]
        assert client.get(f"/bundles/{bundle_id}").json()["rendered_input_hash"] == session_hash(preview.json()["rendered_input"])

        class BrokenPlanner:
            def __init__(self, model: str):
                assert model == "test-broken"

            def generate(self, rendered_input: str):
                raise ProviderOutputError("Invalid JSON", "{}", {"input_tokens": 80,
                    "output_tokens": 5, "total_tokens": 85, "model_calls": 1})

        monkeypatch.setattr(api, "OllamaPlanner", BrokenPlanner)
        broken = client.post(
            f"/workspaces/{workspace_id(config)}/plans",
            json={"bundle_id": bundle_id, "provider": "ollama", "model": "test-broken"},
        )
        assert broken.status_code == 502, broken.text
        failed_run = client.get(f"/planning-runs/{broken.json()['detail']['planning_run_id']}").json()
        assert failed_run["status"] == "failed" and len(failed_run["attempts"]) == 2
        assert client.post(
            f"/plans/{planned.json()['plan_id']}/validate", json={"plan": valid_plan}
        ).json()["valid"] is True

        def check_mutation(mutated: dict, code: str):
            checked = client.post(
                f"/workspaces/{workspace_id(config)}/plans/validate",
                json={"bundle_id": bundle_id, "plan": mutated},
            )
            assert checked.status_code == 200, checked.text
            assert code in {item["code"] for item in checked.json()["findings"]}

        fake_file = deepcopy(valid_plan)
        fake_file["facts"][0]["path"] = "src/nonexistent.ts"
        check_mutation(fake_file, "UNRELATED_EVIDENCE")
        wrong_repository = deepcopy(valid_plan)
        wrong_repository["facts"][0]["repository"] = "pricing-service" if valid_plan["facts"][0]["repository"] != "pricing-service" else "checkout-web"
        check_mutation(wrong_repository, "UNRELATED_EVIDENCE")
        check_mutation(wrong_repository, "WRONG_REPOSITORY")
        out_of_bundle = deepcopy(valid_plan)
        out_of_bundle["facts"][0]["evidence_refs"] = ["E999999"]
        check_mutation(out_of_bundle, "UNKNOWN_EVIDENCE")
        wrong_bundle = deepcopy(valid_plan)
        wrong_bundle["evidence_bundle_id"] = "made-up"
        check_mutation(wrong_bundle, "WRONG_BUNDLE")
        unsafe = deepcopy(valid_plan)
        unsafe["changes"].append({
            "kind": "create_file", "claim_id": "C999", "repository": "checkout-api",
            "path": "../outside.py", "action": "write", "rationale": "test",
            "supporting_fact_ids": [], "order": 999,
        })
        check_mutation(unsafe, "UNSAFE_PATH")
        safe_new = deepcopy(valid_plan)
        safe_new["changes"].append({
            "kind": "create_file", "claim_id": "C998", "repository": "checkout-api",
            "path": "src/currency_policy.py", "action": "add policy", "rationale": "test",
            "supporting_fact_ids": [valid_plan["facts"][0]["claim_id"]], "order": 998,
        })
        assert client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": safe_new},
        ).json()["valid"] is True
        if len(valid_plan["facts"]) > 1:
            unrelated = deepcopy(valid_plan)
            unrelated["facts"][0]["evidence_refs"] = valid_plan["facts"][1]["evidence_refs"]
            check_mutation(unrelated, "UNRELATED_EVIDENCE")
            unsupported_edit = deepcopy(valid_plan)
            other_file = next(fact for fact in valid_plan["facts"] if fact["kind"] == "file" and fact["claim_id"] != valid_plan["facts"][0]["claim_id"])
            unsupported_edit["changes"][0]["repository"] = other_file["repository"]
            unsupported_edit["changes"][0]["path"] = other_file["path"]
            check_mutation(unsupported_edit, "UNRELATED_EVIDENCE")
        relation = deepcopy(valid_plan)
        relation["facts"].append({
            "kind": "depends_on", "claim_id": "F999", "source_node_id": "fake",
            "target_node_id": "fake", "edge_id": "fake", "relation": "calls_route",
            "evidence_refs": valid_plan["facts"][0]["evidence_refs"],
        })
        check_mutation(relation, "FABRICATED_RELATIONSHIP")
        real_relation = next((fact for fact in valid_plan["facts"] if fact["kind"] == "depends_on"), None)
        assert real_relation is not None
        with Session(engine) as session:
            unrelated_real_node = session.scalar(
                select(GraphNode).where(
                    GraphNode.workspace_snapshot_id == first_snapshot,
                    GraphNode.id.notin_([real_relation["source_node_id"], real_relation["target_node_id"]]),
                )
            )
            assert unrelated_real_node is not None
        fabricated_between_real_nodes = deepcopy(valid_plan)
        next(fact for fact in fabricated_between_real_nodes["facts"] if fact["claim_id"] == real_relation["claim_id"])["target_node_id"] = unrelated_real_node.id
        check_mutation(fabricated_between_real_nodes, "FABRICATED_RELATIONSHIP")
        with Session(engine) as session:
            evidence_alias = {value: alias for alias, value in preview.json()["aliases"].items() if alias.startswith("E")}
            route_node = session.scalar(
                select(GraphNode).where(
                    GraphNode.workspace_snapshot_id == first_snapshot,
                    GraphNode.kind == "route",
                    GraphNode.evidence_id.in_(evidence_alias),
                )
            )
            assert route_node is not None
            source = session.get(SourceFile, route_node.file_id)
            repo_snapshot = session.get(RepositorySnapshot, source.repository_snapshot_id)
            service = session.get(Repository, repo_snapshot.repository_id).service
            route_fact = {
                "kind": "route", "claim_id": "F998", "node_id": route_node.id,
                "service": service, "method": route_node.attributes["method"],
                "path_template": route_node.attributes["path"],
                "evidence_refs": [evidence_alias[route_node.evidence_id]],
            }
            database_node = session.scalar(
                select(GraphNode).where(
                    GraphNode.workspace_snapshot_id == first_snapshot,
                    GraphNode.kind == "database_entity",
                    GraphNode.evidence_id.in_(evidence_alias),
                )
            )
            assert database_node is not None
            database_fact = {
                "kind": "database_entity", "claim_id": "F997", "node_id": database_node.id,
                "database": database_node.attributes["database"],
                "schema_name": database_node.attributes["schema"],
                "table": database_node.attributes["table"],
                "evidence_refs": [evidence_alias[database_node.evidence_id]],
            }
            symbol_node = session.scalar(
                select(GraphNode).where(
                    GraphNode.workspace_snapshot_id == first_snapshot,
                    GraphNode.kind.in_(["function", "class"]),
                    GraphNode.evidence_id.in_(evidence_alias),
                )
            )
            assert symbol_node is not None
            symbol_source = session.get(SourceFile, symbol_node.file_id)
            symbol_repo_snapshot = session.get(RepositorySnapshot, symbol_source.repository_snapshot_id)
            symbol_repository = session.get(Repository, symbol_repo_snapshot.repository_id)
            symbol_fact = {
                "kind": "symbol", "claim_id": "F996", "node_id": symbol_node.id,
                "repository": symbol_repository.slug, "path": symbol_source.path,
                "evidence_refs": [evidence_alias[symbol_node.evidence_id]],
            }
        valid_route = deepcopy(valid_plan)
        valid_route["facts"].append(route_fact)
        assert client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_route},
        ).json()["valid"] is True
        wrong_method = deepcopy(valid_route)
        wrong_method["facts"][-1]["method"] = "DELETE"
        check_mutation(wrong_method, "ROUTE_METHOD_MISMATCH")
        wrong_service = deepcopy(valid_route)
        wrong_service["facts"][-1]["service"] = "wrong-service"
        check_mutation(wrong_service, "WRONG_SERVICE")
        valid_database = deepcopy(valid_plan)
        valid_database["facts"].append(database_fact)
        assert client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_database},
        ).json()["valid"] is True
        wrong_namespace = deepcopy(valid_database)
        wrong_namespace["facts"][-1]["database"] = "wrong-namespace"
        check_mutation(wrong_namespace, "DATABASE_NAMESPACE_MISMATCH")
        valid_symbol = deepcopy(valid_plan)
        valid_symbol["facts"].append(symbol_fact)
        assert client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_symbol},
        ).json()["valid"] is True
        wrong_symbol = deepcopy(valid_symbol)
        wrong_symbol["facts"][-1]["node_id"] = route_node.id
        wrong_symbol["facts"][-1]["evidence_refs"] = route_fact["evidence_refs"]
        check_mutation(wrong_symbol, "SYMBOL_NOT_FOUND")
        symbol_wrong_repo = deepcopy(valid_symbol)
        symbol_wrong_repo["facts"][-1]["repository"] = "pricing-service" if symbol_repository.slug != "pricing-service" else "checkout-web"
        check_mutation(symbol_wrong_repo, "WRONG_REPOSITORY")
        with Session(engine) as session, session.begin():
            stored_bundle = session.get(EvidenceBundle, bundle_id)
            original_aliases = dict(stored_bundle.aliases)
            stored_bundle.aliases = {**original_aliases, "E999999": next(iter(original_aliases.values()))}
        corrupt_aliases = client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_plan},
        )
        assert "BUNDLE_INTEGRITY" in {item["code"] for item in corrupt_aliases.json()["findings"]}
        with Session(engine) as session, session.begin():
            session.get(EvidenceBundle, bundle_id).aliases = original_aliases
        source_id = preview.json()["aliases"][valid_plan["facts"][0]["evidence_refs"][0]]
        with Session(engine) as session, session.begin():
            file_id = session.get(Evidence, source_id).file_id
            source = session.get(SourceFile, file_id)
            original = source.content
            source.content = b"tampered"
        assert client.get(f"/evidence/{source_id}").status_code == 409
        tampered = client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_plan},
        )
        assert "STALE_EVIDENCE" in {item["code"] for item in tampered.json()["findings"]}
        with Session(engine) as session, session.begin():
            session.get(SourceFile, file_id).content = original

    broken_job = create_job(postgres_url, config)
    with pytest.raises(GitError):
        run_job(postgres_url, config, broken_job, {"checkout-web": "deadbeef"})
    with Session(engine) as session:
        assert session.get(IngestionJob, broken_job).state == "failed"
        assert session.get(Workspace, workspace_id(config)).active_snapshot_id == first_snapshot

    web = next(repo.path for repo in config.repositories if repo.slug == "checkout-web")
    with (web / "src" / "checkout.ts").open("a", encoding="utf-8") as file:
        file.write("\n// New committed revision for concurrency test.\n")
    git(web, "add", ".")
    git(
        web,
        "-c",
        "user.name=GraphGuard Test",
        "-c",
        "user.email=test@graphguard.invalid",
        "commit",
        "-m",
        "Change",
    )
    concurrent_jobs = [create_job(postgres_url, config) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda job: run_job(postgres_url, config, job), concurrent_jobs))
    with Session(engine) as session:
        assert count(session, WorkspaceSnapshot) == 2
        assert all(session.get(IngestionJob, job).state == "succeeded" for job in concurrent_jobs)
        assert session.get(Workspace, workspace_id(config)).active_snapshot_id != first_snapshot
        assert count(session, RepositorySnapshot) == 6

    with TestClient(api.app) as client:
        old_freshness = client.get(
            f"/workspaces/{workspace_id(config)}/freshness", params={"snapshot_id": first_snapshot}
        ).json()
        assert old_freshness["snapshot_current"] is False
        assert any(row.get("head_changed") for row in old_freshness["repositories"])
        stale = client.post(
            f"/workspaces/{workspace_id(config)}/plans/validate",
            json={"bundle_id": bundle_id, "plan": valid_plan},
        )
        assert "STALE_SNAPSHOT" in {item["code"] for item in stale.json()["findings"]}

    with (web / "src" / "checkout.ts").open("a", encoding="utf-8") as file:
        file.write("\n// Uncommitted change is excluded.\n")
    dirty_job = create_job(postgres_url, config)
    run_job(postgres_url, config, dirty_job)
    with Session(engine) as session:
        assert session.get(IngestionJob, dirty_job).report["reused"] is True
        assert (
            session.get(IngestionJob, dirty_job).report["repositories"]["checkout-web"][
                "dirty_worktree_excluded"
            ]
            is True
        )
        assert count(session, WorkspaceSnapshot) == 2
    with TestClient(api.app) as client:
        dirty_freshness = client.get(f"/workspaces/{workspace_id(config)}/freshness").json()
        assert dirty_freshness["snapshot_current"] is False
        assert any(row.get("dirty_worktree") for row in dirty_freshness["repositories"])
    engine.dispose()


def session_hash(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode()).hexdigest()

def test_imported_fastapi_router_mount_has_source_provenance(postgres_url, tmp_path):
    repo = tmp_path / "repos" / "orders"
    repo.mkdir(parents=True)
    (repo / "app.py").write_text(
        "from fastapi import FastAPI\nfrom .routes import router as orders\n"
        "app = FastAPI()\napp.include_router(orders, prefix='/v2')\n", encoding="utf-8"
    )
    (repo / "routes.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter(prefix='/orders')\n"
        "@router.get('/{id}')\ndef get_order(id): return id\n", encoding="utf-8"
    )
    (repo / "client.ts").write_text(
        'fetch("http://orders.local/v2/orders/1");\n', encoding="utf-8"
    )
    git(repo, "init", "-b", "main")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
        "commit", "-m", "Fixture")
    workspace = tmp_path / "workspace.json"
    workspace.write_text(json.dumps({
        "name": f"Router {uuid4().hex}", "allowed_roots": ["repos"],
        "repositories": [{"slug": "orders", "path": "repos/orders", "service": "orders"}],
        "service_destinations": {"orders.local": "orders"},
    }), encoding="utf-8")
    config = load_workspace(workspace)
    job_id = create_job(postgres_url, config)
    run_job(postgres_url, config, job_id)
    engine = create_engine(postgres_url)
    with Session(engine) as session:
        job = session.get(IngestionJob, job_id)
        assert job.state == "succeeded"
        edge = session.scalar(select(GraphEdge).where(
            GraphEdge.kind == "calls_route", GraphEdge.workspace_snapshot_id == job.snapshot_id
        ))
        assert edge is not None
        assert len(edge.evidence_ids) == 5
        route = session.get(GraphNode, edge.target_id)
        assert route.attributes["path"] == "/v2/orders/{id}"
        evidence = session.scalars(select(Evidence).where(Evidence.id.in_(edge.evidence_ids))).all()
        assert len(evidence) == 5
        assert all(item.origin_kind in {"source", "trusted_configuration"} for item in evidence)
    (repo / "app.py").write_text(
        (repo / "app.py").read_text(encoding="utf-8") +
        "app.include_router(orders, prefix='/v3')\n", encoding="utf-8"
    )
    git(repo, "add", "app.py")
    git(repo, "-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
        "commit", "-m", "Second mount")
    ambiguous_job_id = create_job(postgres_url, config)
    run_job(postgres_url, config, ambiguous_job_id)
    with Session(engine) as session:
        ambiguous_job = session.get(IngestionJob, ambiguous_job_id)
        assert ambiguous_job.state == "succeeded"
        assert session.scalar(select(GraphEdge).where(
            GraphEdge.kind == "calls_route",
            GraphEdge.workspace_snapshot_id == ambiguous_job.snapshot_id,
        )) is None
        assert session.scalar(select(func.count()).select_from(GraphNode).where(
            GraphNode.kind == "route",
            GraphNode.workspace_snapshot_id == ambiguous_job.snapshot_id,
        )) == 1
    engine.dispose()


def test_imported_express_router_mount_has_source_provenance(postgres_url, tmp_path):
    repo = tmp_path / "repos" / "orders"
    repo.mkdir(parents=True)
    (repo / "app.ts").write_text(
        "import express from 'express';\nimport {router as orders} from './routes';\n"
        "const app = express();\napp.use('/v2', orders);\n", encoding="utf-8"
    )
    (repo / "routes.ts").write_text(
        "import express from 'express';\nexport const router = express.Router();\n"
        "router.get('/orders/:id', (_req, res) => res.json({ok:true}));\n",
        encoding="utf-8",
    )
    (repo / "client.ts").write_text(
        'fetch("http://orders.local/v2/orders/1");\n', encoding="utf-8"
    )
    git(repo, "init", "-b", "main")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
        "commit", "-m", "Fixture")
    workspace = tmp_path / "workspace.json"
    workspace.write_text(json.dumps({
        "name": f"Express {uuid4().hex}", "allowed_roots": ["repos"],
        "repositories": [{"slug": "orders", "path": "repos/orders", "service": "orders"}],
        "service_destinations": {"orders.local": "orders"},
    }), encoding="utf-8")
    config = load_workspace(workspace)
    job_id = create_job(postgres_url, config)
    run_job(postgres_url, config, job_id)
    engine = create_engine(postgres_url)
    with Session(engine) as session:
        job = session.get(IngestionJob, job_id)
        assert job.state == "succeeded"
        edge = session.scalar(select(GraphEdge).where(
            GraphEdge.kind == "calls_route", GraphEdge.workspace_snapshot_id == job.snapshot_id
        ))
        assert edge is not None
        assert len(edge.evidence_ids) == 5
        route = session.get(GraphNode, edge.target_id)
        assert route.attributes["path"] == "/v2/orders/:id"
    (repo / "app.ts").write_text(
        (repo / "app.ts").read_text(encoding="utf-8") + "app.use('/v3', orders);\n",
        encoding="utf-8",
    )
    git(repo, "add", "app.ts")
    git(repo, "-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
        "commit", "-m", "Second mount")
    ambiguous_job_id = create_job(postgres_url, config)
    run_job(postgres_url, config, ambiguous_job_id)
    with Session(engine) as session:
        ambiguous_job = session.get(IngestionJob, ambiguous_job_id)
        assert ambiguous_job.state == "succeeded"
        assert session.scalar(select(GraphEdge).where(
            GraphEdge.kind == "calls_route",
            GraphEdge.workspace_snapshot_id == ambiguous_job.snapshot_id,
        )) is None
    engine.dispose()
