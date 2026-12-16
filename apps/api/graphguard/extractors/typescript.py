from __future__ import annotations

import json
import subprocess
from pathlib import Path

from graphguard.extractors.python import (
    ImportedCall,
    ImportedRouterMount,
    ImportReference,
    PythonEdge,
    PythonExtraction,
    PythonNode,
    PythonUnknown,
)

ANALYZER = Path(__file__).resolve().parents[4] / "packages" / "ts-analyzer" / "analyze.cjs"


def extract_typescript(content: str, filename: str) -> PythonExtraction:
    if len(content.encode("utf-8")) > 256_000:
        raise ValueError("TypeScript parser input exceeds limit")
    result = subprocess.run(
        ["node", str(ANALYZER)],
        input=json.dumps({"source": content, "filename": filename}).encode("utf-8"),
        capture_output=True,
        check=False,
        timeout=10,
    )
    if result.returncode:
        raise ValueError(f"TypeScript analyzer exited {result.returncode}")
    if len(result.stdout) > 2_000_000:
        raise ValueError("TypeScript analyzer output exceeds limit")
    payload = json.loads(result.stdout)
    if payload["diagnostics"]:
        raise SyntaxError(f"TypeScript parse diagnostics: {len(payload['diagnostics'])}")
    return PythonExtraction(
        [PythonNode(**node) for node in payload["nodes"]],
        [PythonEdge(**edge) for edge in payload["edges"]],
        [PythonUnknown(**unknown) for unknown in payload["unknowns"]],
        [ImportReference(**reference) for reference in payload["imports"]],
        [ImportedCall(**call) for call in payload["imported_calls"]],
        [ImportedRouterMount(**mount) for mount in payload["imported_router_mounts"]],
    )
