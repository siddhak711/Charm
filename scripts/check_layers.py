#!/usr/bin/env python3
"""Enforces the layer rules in AGENTS.md for the Python packages in agent/. Run: npm run layers

1. A module may import only from its own layer or the layer directly before it.
2. A cross-layer import must target the layer package, never a module inside it.
3. Each layer may use only the third-party packages listed for it below.
4. One package may import another only through the single door listed in DOORS.
"""

import ast
import sys
from pathlib import Path

LAYERS = ["types", "config", "repo", "providers", "service", "runtime", "interface"]
# Third-party packages each layer may use, per package.
TREES = {
    "charm_agent": {
        "types": {"pydantic"},
        "config": {"dotenv"},
        "repo": {"langgraph", "cryptography"},
        "providers": {
            "langchain", "langchain_core", "langchain_openrouter", "langgraph", "langchain_mcp_adapters", "composio", "composio_langchain",
            "playwright", "pypdf", "markdown", "matplotlib", "latex2mathml",
        },  # fmt: skip
        "service": {"deepagents", "langgraph"},
        "runtime": {"langchain_core"},
        "interface": {"fastapi", "uvicorn"},
    },
    # The eval harness. Everything but providers is standard library only.
    "charm_evals": {"providers": {"langchain", "langchain_core"}},
    # The self-improvement loop. Reads the agent's traces and source as files, never imports it.
    "charm_improve": {"config": {"dotenv"}, "providers": {"langchain", "langchain_core"}, "interface": {"fastapi", "pydantic", "uvicorn"}},
}
# (package, layer) -> the one other-package layer it may import. To the eval harness the
# agent is the outside world, reached the same way the HTTP entry point reaches it.
DOORS = {("charm_evals", "providers"): ("charm_agent", "runtime")}
# Package-root files: the package marker, and the entry point that starts the last layer.
ROOT_FILES = {"__init__.py": None, "__main__.py": LAYERS[-1]}

base_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "agent").resolve()
errors: list[str] = []
files = [(PACKAGE, base_dir / PACKAGE, file) for PACKAGE in TREES for file in sorted((base_dir / PACKAGE).rglob("*.py"))]

for PACKAGE, root, file in files:
    PACKAGES = TREES[PACKAGE]
    rel = file.relative_to(root)
    if len(rel.parts) == 1:
        if rel.name not in ROOT_FILES:
            errors.append(f"{PACKAGE}/{rel}: modules must live inside a layer folder")
            continue
        layer, index = None, len(LAYERS)
        only = ROOT_FILES[rel.name]
    else:
        layer = rel.parts[0]
        if layer not in LAYERS:
            errors.append(f'{PACKAGE}/{rel}: "{layer}" is not a layer ({" → ".join(LAYERS)})')
            continue
        index, only = LAYERS.index(layer), None

    # Path of this module's package, relative to PACKAGE, for resolving relative imports.
    here = list(rel.parts[:-1]) + ([] if rel.name == "__init__.py" else [rel.stem])
    pkg_parts = here if rel.name == "__init__.py" else here[:-1]

    for node in ast.walk(ast.parse(file.read_text(), filename=str(file))):
        if isinstance(node, ast.Import):
            targets = [alias.name.split(".") for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # level N climbs N-1 packages above the current one.
            base = pkg_parts[: len(pkg_parts) - (node.level - 1)] if node.level else []
            path = ([PACKAGE, *base] if node.level else []) + (node.module.split(".") if node.module else [])
            targets = [path]
        else:
            continue

        for path in targets:
            top = path[0]
            if top in TREES and top != PACKAGE:
                if tuple(path[:2]) != DOORS.get((PACKAGE, layer)) or len(path) > 2:
                    door = DOORS.get((PACKAGE, layer))
                    errors.append(
                        f'{PACKAGE}/{rel}: may not import "{".".join(path)}"'
                        + (f'; only "{".".join(door)}"' if door else f"; {PACKAGE}.{layer or 'root'} has no door to {top}")
                    )
                continue
            if top != PACKAGE:
                if top in sys.stdlib_module_names:
                    continue
                allowed = PACKAGES.get(layer, set()) if layer else set()
                if top not in allowed:
                    errors.append(f'{PACKAGE}/{rel}: layer "{layer or "root"}" may not use package "{top}"')
                continue
            if len(path) == 1:
                errors.append(f"{PACKAGE}/{rel}: import a layer, not the whole package")
                continue
            target = path[1]
            if target not in LAYERS:
                errors.append(f'{PACKAGE}/{rel}: "{target}" is not a layer')
                continue
            if only is not None:
                if target != only or len(path) > 2:
                    errors.append(f'{PACKAGE}/{rel}: may only import "{PACKAGE}.{only}"')
                continue
            if target == layer:
                continue
            target_index = LAYERS.index(target)
            if target_index > index:
                errors.append(f'{PACKAGE}/{rel}: "{layer}" may not import the later layer "{target}"')
            elif target_index < index - 1:
                errors.append(f'{PACKAGE}/{rel}: "{layer}" skips to "{target}"; it may only import "{LAYERS[index - 1]}"')
            elif len(path) > 2:
                errors.append(f'{PACKAGE}/{rel}: import reaches inside "{target}"; import the layer package instead')

if errors:
    print("\n".join(errors), file=sys.stderr)
    print(f'\n{len(errors)} layer violation(s). Order: {" → ".join(LAYERS)}', file=sys.stderr)
    sys.exit(1)
print(f'python layers ok ({", ".join(TREES)}): {" → ".join(LAYERS)}')
