"use strict";

const ts = require("typescript");

function staticString(node) {
  return node && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node))
    ? node.text
    : null;
}

function extract(source, filename = "source.ts") {
  const scriptKind = filename.endsWith(".tsx") ? ts.ScriptKind.TSX : filename.endsWith(".jsx") ? ts.ScriptKind.JSX : filename.endsWith(".js") ? ts.ScriptKind.JS : ts.ScriptKind.TS;
  const file = ts.createSourceFile(filename, source, ts.ScriptTarget.Latest, true, scriptKind);
  const nodes = [];
  const edges = [];
  const unknowns = [];
  const imports = [];
  const imported_calls = [];
  const imported_router_mounts = [];
  const importBindings = new Map();
  const declarations = new Map();
  const functions = [];
  const expressNames = new Set();
  const routerPrefixes = new Map();
  const exportedRouters = new Set();
  const routerMountLines = new Map();

  const line = (node) => file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
  const endLine = (node) => file.getLineAndCharacterOfPosition(node.getEnd()).line + 1;

  for (const stmt of file.statements) {
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.initializer && ts.isCallExpression(decl.initializer) &&
            (ts.isIdentifier(decl.initializer.expression) && decl.initializer.expression.text === "express")) {
          expressNames.add(decl.name.text);
        }
        if (ts.isIdentifier(decl.name) && decl.initializer && ts.isCallExpression(decl.initializer) &&
            ts.isPropertyAccessExpression(decl.initializer.expression) &&
            ts.isIdentifier(decl.initializer.expression.expression) &&
            decl.initializer.expression.expression.text === "express" &&
            decl.initializer.expression.name.text === "Router") {
          routerPrefixes.set(decl.name.text, undefined);
          if (stmt.modifiers?.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword)) exportedRouters.add(decl.name.text);
        }
        if (ts.isIdentifier(decl.name) && decl.initializer &&
            (ts.isArrowFunction(decl.initializer) || ts.isFunctionExpression(decl.initializer))) {
          const key = `function:${decl.name.text}`;
          const item = {key, kind: "function", start_line: line(decl), end_line: endLine(decl), attributes: {exported: !!stmt.modifiers?.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword)}};
          nodes.push(item);
          declarations.set(decl.name.text, item);
          functions.push({name: decl.name.text, body: decl.initializer.body, parameters: decl.initializer.parameters});
        }
      }
    } else if (ts.isFunctionDeclaration(stmt) && stmt.name) {
      const key = `function:${stmt.name.text}`;
      const item = {key, kind: "function", start_line: line(stmt), end_line: endLine(stmt), attributes: {exported: !!stmt.modifiers?.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword)}};
      nodes.push(item);
      declarations.set(stmt.name.text, item);
      functions.push({name: stmt.name.text, body: stmt.body, parameters: stmt.parameters});
    } else if (ts.isClassDeclaration(stmt) && stmt.name) {
      nodes.push({key: `class:${stmt.name.text}`, kind: "class", start_line: line(stmt), end_line: endLine(stmt), attributes: {exported: !!stmt.modifiers?.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword)}});
    } else if (ts.isImportDeclaration(stmt)) {
      const specifier = staticString(stmt.moduleSpecifier);
      if (specifier !== null) {
        const clause = stmt.importClause;
        if (!clause) imports.push({module: specifier, imported_name: null, alias: "", line: line(stmt)});
        if (clause?.name) {
          imports.push({module: specifier, imported_name: "default", alias: clause.name.text, line: line(stmt)});
          importBindings.set(clause.name.text, true);
        }
        if (clause?.namedBindings && ts.isNamedImports(clause.namedBindings)) {
          for (const binding of clause.namedBindings.elements) {
            imports.push({module: specifier, imported_name: binding.propertyName?.text || binding.name.text, alias: binding.name.text, line: line(stmt)});
            importBindings.set(binding.name.text, true);
          }
        } else if (clause?.namedBindings && ts.isNamespaceImport(clause.namedBindings)) {
          imports.push({module: specifier, imported_name: null, alias: clause.namedBindings.name.text, line: line(stmt)});
          importBindings.set(clause.namedBindings.name.text, true);
        }
      }
    }
  }

  for (const stmt of file.statements) {
    if (!ts.isExpressionStatement(stmt) || !ts.isCallExpression(stmt.expression)) continue;
    const call = stmt.expression;
    if (!ts.isPropertyAccessExpression(call.expression) || call.expression.name.text !== "use" ||
        !ts.isIdentifier(call.expression.expression) || !expressNames.has(call.expression.expression.text)) continue;
    const router = call.arguments.at(-1);
    if (!router || !ts.isIdentifier(router)) continue;
    const prefix = call.arguments.length === 1 ? "" : staticString(call.arguments[0]);
    if (!routerPrefixes.has(router.text)) {
      if (importBindings.has(router.text)) imported_router_mounts.push({alias: router.text, prefix: prefix && prefix.startsWith("/") ? prefix : prefix === "" ? "" : null, line: line(call)});
      continue;
    }
    if (routerPrefixes.get(router.text) !== undefined || prefix === null || (prefix && !prefix.startsWith("/"))) {
      routerPrefixes.set(router.text, null);
      unknowns.push({kind: "route", value: router.text, line: line(call), reason: "dynamic_or_ambiguous_router_prefix"});
    } else {
      routerPrefixes.set(router.text, prefix);
      routerMountLines.set(router.text, line(call));
    }
  }

  function walk(node, owner) {
    let childOwner = owner;
    if (ts.isCallExpression(node)) {
      const callee = node.expression;
      if (ts.isIdentifier(callee) && callee.text === "fetch") {
        const url = staticString(node.arguments[0]);
        if (url === null) {
          unknowns.push({kind: "http_call", value: "dynamic URL", line: line(node), reason: "dynamic_url"});
        } else {
          let method = "GET";
          const options = node.arguments[1];
          if (options && ts.isObjectLiteralExpression(options)) {
            const property = options.properties.find((prop) => ts.isPropertyAssignment(prop) && prop.name.getText(file) === "method");
            if (property) method = staticString(property.initializer)?.toUpperCase() || "UNKNOWN";
          }
          const key = `http_call:${method}:${url}:${line(node)}`;
          nodes.push({key, kind: "http_callsite", start_line: line(node), end_line: endLine(node), attributes: {method, url}});
          if (owner) edges.push({source_key: owner, target_key: key, kind: "contains", line: line(node), rule: "static_fetch"});
        }
      } else if (ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression)) {
        const method = callee.name.text.toUpperCase();
        const receiver = callee.expression.text;
        if ((expressNames.has(receiver) || routerPrefixes.has(receiver)) && ["GET", "POST", "PUT", "PATCH", "DELETE"].includes(method)) {
          const localPath = staticString(node.arguments[0]);
          const prefix = expressNames.has(receiver) ? "" : routerPrefixes.get(receiver);
          if (localPath !== null && localPath.startsWith("/") && prefix !== null) {
            const path = prefix ? `${prefix.replace(/\/$/, "")}/${localPath.replace(/^\//, "")}` : localPath;
            const key = `route:${method}:${path}:${line(node)}`;
            const attributes = routerPrefixes.has(receiver) ? {method, path, router: receiver, mounted: prefix !== undefined, mount_line: routerMountLines.get(receiver) || null, router_exported: exportedRouters.has(receiver)} : {method, path};
            nodes.push({key, kind: "route", start_line: line(node), end_line: endLine(node), attributes});
            childOwner = key;
          } else {
            unknowns.push({kind: "route", value: "dynamic or unmounted route", line: line(node), reason: prefix === null ? "dynamic_or_ambiguous_router_prefix" : "dynamic_path"});
          }
        } else if (owner && importBindings.has(callee.expression.text)) {
          imported_calls.push({source_key: owner, alias: callee.expression.text, member: callee.name.text, line: line(node)});
        }
      } else if (ts.isIdentifier(callee) && ["query", "execute"].includes(callee.text)) {
        const sql = staticString(node.arguments[0]);
        if (sql !== null) {
          const key = `sql_call:${line(node)}:${callee.text}`;
          nodes.push({key, kind: "sql_callsite", start_line: line(node), end_line: endLine(node), attributes: {sql}});
          if (owner) edges.push({source_key: owner, target_key: key, kind: "contains", line: line(node), rule: "static_sql_call"});
        } else {
          unknowns.push({kind: "sql", value: callee.text, line: line(node), reason: "dynamic_sql"});
        }
      } else if (ts.isIdentifier(callee) && owner && declarations.has(callee.text)) {
        edges.push({source_key: owner, target_key: declarations.get(callee.text).key, kind: "calls", line: line(node), rule: "typescript_local_call"});
      } else if (ts.isIdentifier(callee) && owner && importBindings.has(callee.text)) {
        imported_calls.push({source_key: owner, alias: callee.text, member: null, line: line(node)});
      }
    }
    ts.forEachChild(node, (child) => walk(child, childOwner));
  }

  for (const fn of functions) {
    if (fn.body) walk(fn.body, `function:${fn.name}`);
  }
  for (const stmt of file.statements) {
    if (!ts.isFunctionDeclaration(stmt) && !ts.isClassDeclaration(stmt) && !ts.isVariableStatement(stmt)) walk(stmt, null);
  }
  return {nodes, edges, unknowns, imports, imported_calls, imported_router_mounts, diagnostics: file.parseDiagnostics.map((d) => ({line: d.start === undefined ? 0 : file.getLineAndCharacterOfPosition(d.start).line + 1, code: d.code}))};
}

if (require.main === module) {
  const chunks = [];
  process.stdin.on("data", (chunk) => chunks.push(chunk));
  process.stdin.on("end", () => {
    const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    process.stdout.write(JSON.stringify(extract(input.source, input.filename)));
  });
}

module.exports = {extract};
