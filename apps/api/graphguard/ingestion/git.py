from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Timer
from time import monotonic


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str, timeout: int = 15) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"Git command failed: {args[0]}") from exc
    if result.returncode:
        # Git output may contain paths or source text. Keep errors metadata-only.
        raise GitError(f"Git command {args[0]} exited {result.returncode}")
    return result.stdout


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    kind: str
    object_id: str
    path: str


@dataclass(frozen=True)
class HistoryEntry:
    commit: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class HistoryScan:
    commits_scanned: int
    entries: tuple[HistoryEntry, ...]


def _bounded_git(repo: Path, args: tuple[str, ...], *, max_bytes: int, timeout: float) -> bytes:
    """Cap Git stdout and wall time without persisting commit messages or paths outside the scan."""
    if max_bytes < 1 or timeout <= 0:
        raise GitError("History scan limit exhausted")
    try:
        process = subprocess.Popen(
            ["git", "-C", str(repo), *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
    except OSError as exc:
        raise GitError("Git history command could not start") from exc

    def stop() -> None:
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    timer = Timer(timeout, stop)
    timer.start()
    try:
        assert process.stdout is not None
        output = process.stdout.read(max_bytes + 1)
        if len(output) > max_bytes:
            stop()
            raise GitError("Git history output limit exceeded")
        if process.wait() != 0:
            raise GitError("Git history command failed or timed out")
        return output
    finally:
        timer.cancel()
        stop()
        process.wait()
        if process.stdout is not None:
            process.stdout.close()


def scan_history(
    repo: Path, commit: str, indexed_paths: set[str], *, depth: int = 20,
    max_output_bytes: int = 4_000_000, timeout_seconds: float = 15.0,
) -> HistoryScan:
    """Return changed indexed paths in recent ancestors of an explicit revision."""
    if depth < 0 or depth > 50:
        raise ValueError("History depth must be between 0 and 50")
    if len(commit) not in {40, 64} or any(char not in "0123456789abcdef" for char in commit):
        raise ValueError("History revision must be a full lowercase commit ID")
    if depth == 0:
        return HistoryScan(0, ())
    deadline = monotonic() + timeout_seconds
    consumed = 0

    def run(*args: str) -> bytes:
        nonlocal consumed
        output = _bounded_git(repo, args, max_bytes=max_output_bytes - consumed,
                              timeout=deadline - monotonic())
        consumed += len(output)
        return output

    commits = run("rev-list", f"--max-count={depth}", commit).decode("ascii").splitlines()
    entries: list[HistoryEntry] = []
    for ancestor in commits:
        if len(ancestor) not in {40, 64} or any(char not in "0123456789abcdef" for char in ancestor):
            raise GitError("Git returned an invalid ancestor ID")
        changed = run("diff-tree", "--root", "--no-ext-diff", "--no-commit-id",
                      "--name-only", "-r", "-z", "-m", ancestor)
        paths = tuple(sorted({value.decode("utf-8", errors="surrogateescape").replace("\\", "/")
                              for value in changed.split(b"\0") if value}
                             & indexed_paths))
        if paths:
            entries.append(HistoryEntry(ancestor, paths))
    return HistoryScan(len(commits), tuple(entries))


def revision(repo: Path, requested: str = "HEAD") -> str:
    if requested != "HEAD" and not all(c in "0123456789abcdefABCDEF" for c in requested):
        raise ValueError("Revision must be HEAD or a commit hex ID")
    return git(repo, "rev-parse", "--verify", f"{requested}^{{commit}}").decode("ascii").strip()


def is_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain=v1", "--untracked-files=normal"))


def tree(repo: Path, commit: str) -> list[TreeEntry]:
    entries: list[TreeEntry] = []
    for item in git(repo, "ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not item:
            continue
        header, path_bytes = item.split(b"\t", 1)
        mode, kind, object_id = header.decode("ascii").split(" ")
        path = path_bytes.decode("utf-8", errors="surrogateescape").replace("\\", "/")
        entries.append(TreeEntry(mode, kind, object_id, path))
    return entries


def blob(repo: Path, object_id: str, *, max_bytes: int = 256_000) -> bytes | None:
    if len(object_id) not in (40, 64) or any(c not in "0123456789abcdef" for c in object_id):
        raise ValueError("Invalid Git object ID")
    size = int(git(repo, "cat-file", "-s", object_id).decode("ascii"))
    if size > max_bytes:
        return None
    content = git(repo, "cat-file", "blob", object_id)
    if len(content) != size:
        raise GitError("Git object size changed during read")
    return content
