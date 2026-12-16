import shutil
import subprocess
from pathlib import Path

import pytest
from graphguard.config import RepositoryConfig
from graphguard.ingestion.git import GitError, is_dirty, revision, scan_history
from graphguard.ingestion.snapshot import scan_repository, source_lines, stable_id


def test_source_lines_unicode_and_mixed_newlines():
    assert source_lines("α\r\nβ\nγ\rδ".encode()) == ["α", "β", "γ", "δ"]


def test_stable_id_scopes_identity():
    assert stable_id("repo1", "a.py") != stable_id("repo2", "a.py")


def test_fixture_scan_uses_committed_source(tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    path = tmp_path / "checkout-web"
    shutil.copytree(root / "fixtures" / "templates" / "checkout-web", path)
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)
    git("init", "-b", "main")
    git("add", ".")
    git("-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
        "commit", "-m", "Fixture")
    repo = RepositoryConfig(slug="checkout-web", path=path, service="checkout-web")
    result = scan_repository(repo, revision(path))
    assert any(item.path == "src/checkout.ts" for item in result.files)
    assert all(".git" not in item.path for item in result.files)


def test_committed_snapshot_excludes_worktree_and_secrets(tmp_path: Path):
    def git(*args: str):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init")
    (tmp_path / "main.py").write_text("amount = 1\n", encoding="utf-8")
    (tmp_path / "secret.pem").write_text("private", encoding="utf-8")
    (tmp_path / ".graphguardignore").write_text("ignored.py\n", encoding="utf-8")
    (tmp_path / "ignored.py").write_text("ignored = True\n", encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")
    commit = revision(tmp_path)
    (tmp_path / "main.py").write_text("amount = 2\n", encoding="utf-8")
    repo = RepositoryConfig(slug="fixture", path=tmp_path, service="fixture")
    result = scan_repository(repo, commit)
    assert is_dirty(tmp_path)
    assert [file.path for file in result.files] == ["main.py"]
    assert result.files[0].content == b"amount = 1\n"
    assert result.skipped["mandatory_exclusion"] == 1
    assert result.skipped["ignore_rule"] == 1


def test_history_is_bounded_to_indexed_paths_and_ancestors(tmp_path: Path):
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    def commit(message: str) -> str:
        git("add", ".")
        git("-c", "user.name=GraphGuard Test", "-c", "user.email=test@graphguard.invalid",
            "commit", "-m", message)
        return revision(tmp_path)

    git("init", "-b", "main")
    (tmp_path / "a.py").write_text("value = 1\n", encoding="utf-8")
    (tmp_path / "secret.pem").write_text("excluded\n", encoding="utf-8")
    root = commit("root")
    (tmp_path / "a.py").write_text("value = 2\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("other = 2\n", encoding="utf-8")
    pinned = commit("pinned")
    (tmp_path / "b.py").write_text("other = 3\n", encoding="utf-8")
    future = commit("future")

    result = scan_history(tmp_path, pinned, {"a.py", "b.py"}, depth=2)
    assert result.commits_scanned == 2
    assert result.entries[0].commit == pinned
    assert result.entries[0].paths == ("a.py", "b.py")
    assert result.entries[1].commit == root
    assert result.entries[1].paths == ("a.py",)
    assert future not in {item.commit for item in result.entries}
    assert scan_history(tmp_path, pinned, {"a.py", "b.py"}, depth=1).commits_scanned == 1
    assert scan_history(tmp_path, pinned, {"a.py"}, depth=0).entries == ()
    with pytest.raises(GitError, match="limit"):
        scan_history(tmp_path, pinned, {"a.py"}, max_output_bytes=1)
