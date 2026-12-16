"""Materialize the pre-labeled held-out corpus as immutable local Git repositories."""

from __future__ import annotations

import shutil
from pathlib import Path

from generate_eval_corpus import git, verify_existing

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "fixtures" / "heldout"
DESTINATION = ROOT / ".local" / "eval" / "heldout"


def main() -> None:
    repos = DESTINATION / "repos"
    repos.mkdir(parents=True, exist_ok=True)
    for template in sorted((SOURCE / "repos").iterdir()):
        target = repos / template.name
        if target.exists():
            if not (target / ".git").is_dir():
                raise RuntimeError(f"Refusing to overwrite non-Git directory: {target}")
            verify_existing(target, template, SOURCE / "absent_extra")
            continue
        shutil.copytree(template, target)
        git(target, "init", "-b", "main")
        git(target, "add", ".")
        git(target, "-c", "user.name=GraphGuard Eval",
            "-c", "user.email=eval@graphguard.invalid",
            "commit", "-m", "Pinned held-out extraction corpus")
    workspace = DESTINATION / "workspace.json"
    expected = (SOURCE / "workspace.json").read_bytes()
    if workspace.exists() and workspace.read_bytes() != expected:
        raise RuntimeError(f"Held-out workspace differs from fixture: {workspace}")
    workspace.write_bytes(expected)
    print(workspace)


if __name__ == "__main__":
    main()
