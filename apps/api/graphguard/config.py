from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RepositoryConfig(BaseModel):
    slug: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    path: Path
    service: str


class WorkspaceConfig(BaseModel):
    name: str
    allowed_roots: list[Path]
    repositories: list[RepositoryConfig]
    service_destinations: dict[str, str] = {}
    database_namespaces: dict[str, str] = {}
    verification_commands: list[dict] = []
    history_depth: int = Field(default=20, ge=0, le=50)

    @model_validator(mode="after")
    def unique_repositories(self) -> WorkspaceConfig:
        slugs = [repo.slug for repo in self.repositories]
        if len(set(slugs)) != len(slugs):
            raise ValueError("Repository slugs must be unique")
        return self

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GRAPHGUARD_", env_file=".env", extra="ignore")
    database_url: str = (
        "postgresql+psycopg://graphguard:graphguard_local@127.0.0.1:54329/graphguard"
    )
    workspace_config: Path = Path("workspace.example.json")
    allowed_origins: str = "http://127.0.0.1:3000"


def load_workspace(path: Path) -> WorkspaceConfig:
    path = path.resolve(strict=True)
    raw = json.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    raw["allowed_roots"] = [(base / item).resolve() for item in raw["allowed_roots"]]
    for item in raw["repositories"]:
        item["path"] = (base / item["path"]).resolve()
    config = WorkspaceConfig.model_validate(raw)
    for repo in config.repositories:
        resolved = repo.path.resolve(strict=True)
        if not any(
            resolved.is_relative_to(root.resolve(strict=True)) for root in config.allowed_roots
        ):
            raise ValueError(f"Repository {repo.slug} is outside allowed roots")
        if not (resolved / ".git").exists():
            raise ValueError(f"Repository {repo.slug} is not a Git repository")
    return config
