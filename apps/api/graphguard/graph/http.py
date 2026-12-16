from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class HttpCall:
    node_id: str
    evidence_id: str
    url: str
    method: str


@dataclass(frozen=True)
class HttpRoute:
    node_id: str
    evidence_id: str
    service: str
    path: str
    method: str
    mount_evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class HttpResolution:
    call: HttpCall
    route: HttpRoute | None
    destination_key: str | None
    status: str
    reason: str


def _segments(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.strip("/").split("/") if part)


def compatible_path(call_path: str, route_path: str) -> bool:
    call_parts = _segments(call_path)
    route_parts = _segments(route_path)
    if len(call_parts) != len(route_parts):
        return False
    for call, route in zip(call_parts, route_parts):
        call_parameter = call.startswith(":") or (call.startswith("{") and call.endswith("}"))
        route_parameter = route.startswith(":") or (route.startswith("{") and route.endswith("}"))
        if call != route and not (call_parameter or route_parameter):
            return False
    return True


def resolve_http(
    calls: list[HttpCall],
    routes: list[HttpRoute],
    destinations: dict[str, str],
) -> list[HttpResolution]:
    results = []
    for call in calls:
        parsed = urlsplit(call.url)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname is None
            or parsed.username
            or parsed.password
        ):
            results.append(
                HttpResolution(call, None, None, "unresolved", "invalid_or_dynamic_destination")
            )
            continue
        service = destinations.get(parsed.hostname)
        if service is None:
            results.append(
                HttpResolution(call, None, None, "unresolved", "destination_not_configured")
            )
            continue
        matches = [
            route
            for route in routes
            if route.service == service
            and route.method == call.method
            and compatible_path(parsed.path, route.path)
        ]
        if len(matches) == 1:
            results.append(
                HttpResolution(
                    call, matches[0], parsed.hostname, "resolved", "exact_service_method_template"
                )
            )
        elif matches:
            results.append(
                HttpResolution(
                    call, None, parsed.hostname, "ambiguous", "multiple_compatible_routes"
                )
            )
        else:
            results.append(
                HttpResolution(call, None, parsed.hostname, "unresolved", "route_not_found")
            )
    return results
