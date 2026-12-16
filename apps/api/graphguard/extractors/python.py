from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PythonNode:
    key: str
    kind: str
    start_line: int
    end_line: int
    attributes: dict


@dataclass(frozen=True)
class PythonEdge:
    source_key: str
    target_key: str
    kind: str
    line: int
    rule: str


@dataclass(frozen=True)
class PythonUnknown:
    kind: str
    value: str
    line: int
    reason: str


@dataclass(frozen=True)
class ImportReference:
    module: str
    imported_name: str | None
    alias: str
    line: int


@dataclass(frozen=True)
class ImportedCall:
    source_key: str
    alias: str
    member: str | None
    line: int


@dataclass(frozen=True)
class ImportedRouterMount:
    alias: str
    prefix: str | None
    line: int


@dataclass(frozen=True)
class PythonExtraction:
    nodes: list[PythonNode]
    edges: list[PythonEdge]
    unknowns: list[PythonUnknown]
    imports: list[ImportReference]
    imported_calls: list[ImportedCall]
    imported_router_mounts: list[ImportedRouterMount] = field(default_factory=list)


def _route(decorator: ast.expr, router_prefixes: dict[str, str | None]) -> tuple[str, str] | None:
    if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
        return None
    method = decorator.func.attr.upper()
    if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        return None
    if (
        not isinstance(decorator.func.value, ast.Name)
        or decorator.func.value.id not in router_prefixes
    ):
        return None
    if (
        not decorator.args
        or not isinstance(decorator.args[0], ast.Constant)
        or not isinstance(decorator.args[0].value, str)
    ):
        return None
    prefix = router_prefixes[decorator.func.value.id]
    if prefix is None:
        return None
    path = decorator.args[0].value
    if not path.startswith("/"):
        return None
    return method, f"{prefix.rstrip('/')}/{path.lstrip('/')}" if prefix else path


def extract_python(content: str) -> PythonExtraction:
    module = ast.parse(content)
    nodes: list[PythonNode] = []
    edges: list[PythonEdge] = []
    unknowns: list[PythonUnknown] = []
    imports: list[ImportReference] = []
    imported_calls: list[ImportedCall] = []
    imported_router_mounts: list[ImportedRouterMount] = []
    imported_aliases: set[str] = set()
    declarations: dict[str, PythonNode] = {}
    functions: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    router_prefixes: dict[str, str | None] = {}
    routers: set[str] = set()

    for stmt in module.body:
        if (
            isinstance(stmt, ast.Assign)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Name)
            and stmt.value.func.id in {"FastAPI", "APIRouter"}
        ):
            prefix_arg = next((keyword.value for keyword in stmt.value.keywords if keyword.arg == "prefix"), None)
            prefix = (prefix_arg.value if isinstance(prefix_arg, ast.Constant) and
                      isinstance(prefix_arg.value, str) and prefix_arg.value.startswith("/")
                      else None if prefix_arg is not None else "")
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    router_prefixes[target.id] = prefix
                    if stmt.value.func.id == "APIRouter":
                        routers.add(target.id)

    included: set[str] = set()
    include_lines: dict[str, int] = {}
    for stmt in module.body:
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and
                isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == "include_router" and
                isinstance(stmt.value.func.value, ast.Name) and
                stmt.value.func.value.id in router_prefixes and
                stmt.value.func.value.id not in routers and
                stmt.value.args and isinstance(stmt.value.args[0], ast.Name)):
            continue
        router_name = stmt.value.args[0].id
        prefix_arg = next((keyword.value for keyword in stmt.value.keywords if keyword.arg == "prefix"), None)
        prefix = (prefix_arg.value if isinstance(prefix_arg, ast.Constant) and
                  isinstance(prefix_arg.value, str) and prefix_arg.value.startswith("/")
                  else None if prefix_arg is not None else "")
        if router_name not in router_prefixes:
            imported_router_mounts.append(ImportedRouterMount(router_name, prefix, stmt.lineno))
            continue
        if router_name in included or (prefix_arg is not None and not (
            isinstance(prefix_arg, ast.Constant) and isinstance(prefix_arg.value, str) and
            prefix_arg.value.startswith("/"))):
            router_prefixes[router_name] = None
        elif prefix_arg is not None and router_prefixes[router_name] is not None:
            router_prefixes[router_name] = prefix_arg.value.rstrip("/") + router_prefixes[router_name]
        included.add(router_name)
        include_lines[router_name] = stmt.lineno

    for stmt in module.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(stmt, ast.ClassDef) else "function"
            key = f"{kind}:{stmt.name}"
            node = PythonNode(key, kind, stmt.lineno, stmt.end_lineno or stmt.lineno, {})
            nodes.append(node)
            declarations[stmt.name] = node
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(stmt)
                for decorator in stmt.decorator_list:
                    route = _route(decorator, router_prefixes)
                    if route:
                        method, path = route
                        route_key = f"route:{method}:{path}:{stmt.name}"
                        nodes.append(
                            PythonNode(
                                route_key,
                                "route",
                                decorator.lineno,
                                decorator.end_lineno or decorator.lineno,
                                {"method": method, "path": path, **(
                                    {"router": decorator.func.value.id,
                                     "mounted": decorator.func.value.id in included,
                                     "mount_line": include_lines.get(decorator.func.value.id)}
                                    if isinstance(decorator.func.value, ast.Name) and
                                    decorator.func.value.id in routers else {})},
                            )
                        )
                        edges.append(
                            PythonEdge(
                                key, route_key, "declares_route", decorator.lineno, "fastapi_route"
                            )
                        )
                    elif isinstance(decorator, ast.Call) and isinstance(
                        decorator.func, ast.Attribute
                    ):
                        unknowns.append(
                            PythonUnknown(
                                "route",
                                ast.unparse(decorator.func),
                                decorator.lineno,
                                "dynamic_or_unsupported_decorator",
                            )
                        )
        elif isinstance(stmt, ast.ImportFrom):
            module_name = "." * stmt.level + (stmt.module or "")
            for imported in stmt.names:
                if imported.name == "*":
                    unknowns.append(
                        PythonUnknown("import", module_name, stmt.lineno, "star_import")
                    )
                    continue
                alias = imported.asname or imported.name
                imports.append(ImportReference(module_name, imported.name, alias, stmt.lineno))
                imported_aliases.add(alias)
        elif isinstance(stmt, ast.Import):
            for imported in stmt.names:
                alias = imported.asname or imported.name.split(".")[0]
                imports.append(ImportReference(imported.name, None, alias, stmt.lineno))
                imported_aliases.add(alias)

    for function in functions:
        local_names = {
            arg.arg
            for arg in function.args.posonlyargs + function.args.args + function.args.kwonlyargs
        }
        local_names.update(
            node.id
            for node in ast.walk(function)
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
        )
        for node in ast.walk(function):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                target = declarations.get(node.func.id)
                if target and node.func.id not in local_names and target.kind == "function":
                    edges.append(
                        PythonEdge(
                            f"function:{function.name}",
                            target.key,
                            "calls",
                            node.lineno,
                            "python_local_call",
                        )
                    )
                elif node.func.id not in local_names and target is None:
                    if node.func.id in imported_aliases:
                        imported_calls.append(
                            ImportedCall(
                                f"function:{function.name}", node.func.id, None, node.lineno
                            )
                        )
                    else:
                        unknowns.append(
                            PythonUnknown("call", node.func.id, node.lineno, "unresolved_callee")
                        )
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in imported_aliases
                and node.func.value.id not in local_names
            ):
                imported_calls.append(
                    ImportedCall(
                        f"function:{function.name}", node.func.value.id, node.func.attr, node.lineno
                    )
                )
    return PythonExtraction(nodes, edges, unknowns, imports, imported_calls, imported_router_mounts)
