from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath

import pathspec

from graphguard.config import RepositoryConfig
from graphguard.ingestion.git import blob, tree

EXTRACTOR_VERSION = "0.5.0"
ALLOWED_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".sql"}
BLOCKED_PARTS = {
    "node_modules",
    "dist",
    "build",
    ".next",
    "__pycache__",
    ".venv",
    "venv",
    "coverage",
    ".git",
}
BLOCKED_NAMES = {".env", "id_rsa", "id_ed25519", "credentials.json", "secrets.json"}
BLOCKED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".crt", ".lock"}
SECRET_MARKERS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"(?:AKIA|ASIA)[A-Z0-9]{16}"),
)


def stable_id(*parts: str) -> str:
    data = "\0".join(parts).encode("utf-8", errors="surrogateescape")
    return hashlib.sha256(data).hexdigest()


def source_lines(content: bytes) -> list[str]:
    return content.decode("utf-8", errors="strict").splitlines()


@dataclass(frozen=True)
class IndexedFile:
    path: str
    blob_id: str
    content_hash: str
    content: bytes
    line_count: int


@dataclass
class ScanResult:
    files: list[IndexedFile]
    skipped: dict[str, int]
    bytes_indexed: int


def _ignored(path: str, ignore_specs: dict[str, pathspec.PathSpec]) -> bool:
    for directory, spec in ignore_specs.items():
        if directory and not path.startswith(directory + "/"):
            continue
        relative = path[len(directory) + 1 :] if directory else path
        if spec.match_file(relative):
            return True
    return False


def scan_repository(
    repo: RepositoryConfig,
    commit: str,
    *,
    max_files: int = 3000,
    max_file_bytes: int = 256_000,
    max_total_bytes: int = 20_000_000,
) -> ScanResult:
    entries = tree(repo.path, commit)
    ignore_specs: dict[str, pathspec.PathSpec] = {}
    for entry in entries:
        if entry.kind == "blob" and PurePosixPath(entry.path).name in {
            ".gitignore",
            ".graphguardignore",
        }:
            data = blob(repo.path, entry.object_id, max_bytes=64_000)
            if data is not None:
                directory = str(PurePosixPath(entry.path).parent)
                directory = "" if directory == "." else directory
                previous = ignore_specs.get(directory)
                patterns = data.decode("utf-8", errors="replace").splitlines()
                if previous:
                    patterns = [*previous.patterns, *patterns]
                ignore_specs[directory] = pathspec.PathSpec.from_lines("gitwildmatch", patterns)
    files: list[IndexedFile] = []
    skipped: Counter[str] = Counter()
    total = 0
    for entry in entries:
        path = entry.path
        pure = PurePosixPath(path)
        if path.startswith("/") or ".." in pure.parts or "\\" in path:
            skipped["unsafe_path"] += 1
            continue
        if entry.kind == "commit" or entry.mode == "160000":
            skipped["submodule"] += 1
            continue
        if entry.mode == "120000":
            skipped["symlink"] += 1
            continue
        if entry.kind != "blob":
            skipped["unsupported_object"] += 1
            continue
        if (
            any(part in BLOCKED_PARTS for part in pure.parts)
            or pure.name in BLOCKED_NAMES
            or pure.name.startswith(".env.")
            or pure.suffix.lower() in BLOCKED_SUFFIXES
        ):
            skipped["mandatory_exclusion"] += 1
            continue
        if _ignored(path, ignore_specs):
            skipped["ignore_rule"] += 1
            continue
        if pure.suffix.lower() not in ALLOWED_SUFFIXES:
            skipped["unsupported_extension"] += 1
            continue
        content = blob(repo.path, entry.object_id, max_bytes=max_file_bytes)
        if content is None:
            skipped["oversized_file"] += 1
            continue
        if b"\0" in content:
            skipped["binary"] += 1
            continue
        if any(pattern.search(content) for pattern in SECRET_MARKERS):
            skipped["secret_marker"] += 1
            continue
        try:
            lines = source_lines(content)
        except UnicodeDecodeError:
            skipped["invalid_utf8"] += 1
            continue
        if len(files) >= max_files or total + len(content) > max_total_bytes:
            raise ValueError("Repository ingestion limit exceeded")
        files.append(
            IndexedFile(
                path, entry.object_id, hashlib.sha256(content).hexdigest(), content, len(lines)
            )
        )
        total += len(content)
    return ScanResult(files, dict(skipped), total)
