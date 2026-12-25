"""Keep fixture-plan scope, structural validation and human review separate."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from statistics import mean

from graphguard import api
from graphguard.config import load_workspace
from graphguard.db import EvidenceBundle
from graphguard.ingestion.indexer import workspace_id
from graphguard.planning.providers import FixturePlanner
from graphguard.planning.schemas import ChangePlan
from graphguard.planning.validate import validate_plan
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]


def score_scope(
    plan: ChangePlan, relevant: set[str], required: list[str] | None, optional: Sequence[str] = ()
) -> dict:
    modified = {f"{c.repository}:{c.path}" for c in plan.changes if c.kind == "modify_file"}
    created = {f"{c.repository}:{c.path}" for c in plan.changes if c.kind == "create_file"}
    planned = modified | created
    matched = planned & relevant
    targets = set(required or [])
    missing = targets - modified
    extra = (modified - targets - set(optional)) | created
    has_unknown = any(u.description.strip() for u in plan.unknowns)
    if required is None:
        kind = "unsupported"
        nonempty = None
        scope_matches = not planned and has_unknown
    elif required:
        kind = "edit"
        nonempty = bool(planned)
        scope_matches = not missing and not extra
    else:
        kind = "review"
        cited = {f"{f.repository}:{f.path}" for f in plan.facts if f.kind in {"file", "symbol"}}
        nonempty = bool(cited)
        scope_matches = not planned and nonempty and relevant <= cited

    precision = len(matched) / len(planned) if planned else 0.0
    return {
        "kind": kind,
        "planned_files": sorted(planned),
        "gold_relevant_files": sorted(relevant),
        "file_precision": precision if relevant else None,
        "file_recall": len(matched) / len(relevant) if relevant else None,
        "answerable_nonempty": nonempty,
        "missing_edits": sorted(missing),
        "extra_edits": sorted(extra),
        "has_unknown": has_unknown,
        "scope_matches": scope_matches,
        "missing_verification": not any(v.command_id.strip() for v in plan.verification) if relevant else None,
        "missing_risk": not any(r.assessment.strip() for r in plan.risks) if relevant else None,
        "semantic_issue_satisfaction": None,
        "semantic_edit_adequacy": None,
        "semantic_ordering": None,
        "semantic_compatibility": None,
        "verification_adequacy": None,
    }


def main() -> None:
    config = load_workspace(api.settings.workspace_config)
    workspace = workspace_id(config)
    fixtures = ROOT / "fixtures"
    labels = json.loads((fixtures / "evaluation_cases.json").read_text(encoding="utf-8"))
    references = json.loads((fixtures / "plan_expectations.json").read_text(encoding="utf-8"))
    rows = []
    with Session(api.engine) as session:
        for case in labels["cases"] + references["unsupported"]:
            retrieved = api.retrieve_workspace(workspace, api.RetrieveRequest(issue=case["issue"]), session)
            preview = api.context_preview(workspace, api.ContextPreviewRequest(
                retrieval_run_id=retrieved["retrieval_run_id"], issue=case["issue"], mode="compact"), session)
            bundle = session.get(EvidenceBundle, preview["bundle_id"])
            generated = FixturePlanner().generate(case["issue"], bundle, session, config)
            validation = validate_plan(session, generated.plan, bundle, config)
            label = references["answerable"][case["id"]] if "split" in case else {}
            scope = score_scope(
                generated.plan, set(case.get("relevant_files", [])),
                label.get("required_edits"), label.get("optional_edits", []),
            )
            rows.append({
                "id": case["id"], "split": case.get("split", "unsupported"),
                "structural_valid": validation["valid"],
                "unsupported_claims": sum(item["status"] == "unsupported" for item in validation["claims"]),
                **scope,
                "provider_model_calls": generated.usage["model_calls"],
                "plan": generated.plan.model_dump(),
            })
    aggregates = {}
    for split in ("development", "heldout", "unsupported"):
        subset = [row for row in rows if row["split"] == split]
        aggregates[split] = {
            "cases": len(subset),
            "structurally_valid": sum(row["structural_valid"] for row in subset),
            "scope_matches": sum(row["scope_matches"] for row in subset),
            "semantic_quality_rated": 0,
        }
        if split != "unsupported":
            aggregates[split].update(
                mean_file_precision=mean(row["file_precision"] for row in subset),
                mean_file_recall=mean(row["file_recall"] for row in subset),
                nonempty_plans=sum(row["answerable_nonempty"] for row in subset),
                missing_verification=sum(row["missing_verification"] for row in subset),
                missing_risk=sum(row["missing_risk"] for row in subset),
            )
    report = {"protocol": "fixture provider only; scope and localization proxies, human review pending",
              "snapshot_id": retrieved["snapshot_id"], "aggregates": aggregates, "cases": rows}
    destination = ROOT / ".local" / "eval"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "plan_quality.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (destination / "plan_quality.csv").open("w", encoding="utf-8", newline="") as output:
        fields = [key for key in rows[0] if key != "plan"]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(row[k]) if isinstance(row[k], list) else row[k] for k in fields})
    print(json.dumps(aggregates, indent=2))


if __name__ == "__main__":
    main()
