import json

import pytest
from eval_plan_quality import ROOT, score_scope
from graphguard.planning.schemas import ChangePlan, CreateFile, FileFact, ModifyFile, Unknown

API = "checkout-api:src/server.ts"
PRICING = "pricing-service:app/main.py"


def plan(*edits: str, files: tuple[str, ...] = (), gap: str = "", request: bool = False) -> ChangePlan:
    facts, changes = [], []
    for i, path in enumerate((*edits, *files), 1):
        repo, name = path.split(":")
        facts.append(FileFact(claim_id=f"F{i}", repository=repo, path=name, evidence_refs=[f"E{i}"]))
        if i <= len(edits):
            changes.append(ModifyFile(
                claim_id=f"C{i}", repository=repo, path=name, action="Update", rationale="Requested",
                supporting_fact_ids=[f"F{i}"], order=i,
            ))
    return ChangePlan(
        workspace_snapshot_id="s", evidence_bundle_id="b", issue="issue", summary="summary",
        facts=facts, changes=changes, verification=[], risks=[],
        unknowns=[Unknown(claim_id="U1", description=gap, needs_more_evidence=request)],
    )


def test_reference_scope_is_separate_from_retrieval_relevance():
    fixtures = ROOT / "fixtures"
    cases = json.loads((fixtures / "evaluation_cases.json").read_text(encoding="utf-8"))["cases"]
    labels = json.loads((fixtures / "plan_expectations.json").read_text(encoding="utf-8"))
    assert labels["answerable"].keys() == {case["id"] for case in cases}
    ids = [case["id"] for case in cases + labels["unsupported"]]
    assert len(set(ids)) == len(ids)
    for case in cases:
        label = labels["answerable"][case["id"]]
        edits = set(label["required_edits"]) | set(label.get("optional_edits", []))
        assert edits <= set(case["relevant_files"])
        assert label["verification"] and label["risk"]
    assert all(control["gap"] for control in labels["unsupported"])


def test_edits_need_required_files_and_no_unrelated_edits():
    assert not score_scope(plan(), {API}, [API])["scope_matches"]
    assert not score_scope(plan(API, PRICING), {API}, [API])["scope_matches"]
    assert not score_scope(plan(API, PRICING), {API, PRICING}, [API])["scope_matches"]
    assert score_scope(plan(API, PRICING), {API, PRICING}, [API], (PRICING,))["scope_matches"]
    created = plan(API)
    created.changes[0] = CreateFile(**created.changes[0].model_dump(exclude={"kind"}))
    assert not score_scope(created, {API}, [API])["scope_matches"]
    partial = score_scope(plan(API), {API, PRICING}, [API, PRICING])
    assert not partial["scope_matches"]
    assert partial["missing_edits"] == [PRICING]
    scoped = score_scope(plan(API), {API, PRICING}, [API])
    assert scoped["scope_matches"]
    assert scoped["file_recall"] == 0.5
    assert scoped["missing_verification"] and scoped["missing_risk"]
    assert scoped["semantic_issue_satisfaction"] is None


def test_read_only_review_requires_evidence_without_edits():
    assert not score_scope(plan(), {API}, [])["scope_matches"]
    assert not score_scope(plan(API), {API}, [])["scope_matches"]
    assert not score_scope(plan(files=(PRICING,)), {API}, [])["scope_matches"]
    reviewed = score_scope(plan(files=(API,)), {API}, [])
    assert reviewed["scope_matches"] and reviewed["answerable_nonempty"]


@pytest.mark.parametrize("response,expected", [
    (plan(), False),
    (plan(gap="No recorded runtime arguments"), True),
    (plan(gap=" ", request=True), False),
    (plan(API, gap="Missing runtime URL", request=True), False),
    (plan(gap="Missing runtime URL", request=True), True),
])
def test_unsupported_needs_explicit_uncertainty_without_edits(response, expected):
    result = score_scope(response, set(), None)
    assert result["scope_matches"] is expected
    assert result["file_recall"] is result["file_precision"] is None
    assert result["answerable_nonempty"] is None
