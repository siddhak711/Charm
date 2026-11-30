#!/usr/bin/env python3
"""Enforces the layer rules in AGENTS.md for the Python agent. Run: npm run layers

1. A module may import only from its own layer or the layer directly before it.
2. A cross-layer import must target the layer package, never a module inside it.
3. Each layer may use only the third-party packages listed for it below.
"""

import ast
import sys
from pathlib import Path

PACKAGE = "charm_agent"
LAYERS = ["types", "config", "repo", "providers", "service", "runtime", "interface"]
PACKAGES = {
    "types": {"pydantic"},
    "config": {"dotenv"},
    "repo": {"langgraph"},
    "providers": {"langchain", "langchain_mcp_adapters"},
    "service": {"deepagents", "langgraph"},
    "runtime": {"langchain_core"},
    "interface": {"fastapi", "uvicorn"},
}
# Package-root files: the package marker, and the entry point that starts the last layer.
ROOT_FILES = {"__init__.py": None, "__main__.py": LAYERS[-1]}

root = Path(sys.argv[1] if len(sys.argv) > 1 else "agent/charm_agent").resolve()
errors: list[str] = []


for file in sorted(root.rglob("*.py")):
    rel = file.relative_to(root)
    if len(rel.parts) == 1:
        if rel.name not in ROOT_FILES:
            errors.append(f"{rel}: modules must live inside a layer folder")
            continue
        layer, index = None, len(LAYERS)
        only = ROOT_FILES[rel.name]
    else:
        layer = rel.parts[0]
        if layer not in LAYERS:
            errors.append(f'{rel}: "{layer}" is not a layer ({" → ".join(LAYERS)})')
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
            if top != PACKAGE:
                if top in sys.stdlib_module_names:
                    continue
                allowed = PACKAGES.get(layer, set()) if layer else set()
                if top not in allowed:
                    errors.append(f'{rel}: layer "{layer or "root"}" may not use package "{top}"')
                continue
            if len(path) == 1:
                errors.append(f"{rel}: import a layer, not the whole package")
                continue
            target = path[1]
            if target not in LAYERS:
                errors.append(f'{rel}: "{target}" is not a layer')
                continue
            if only is not None:
                if target != only or len(path) > 2:
                    errors.append(f'{rel}: may only import "{PACKAGE}.{only}"')
                continue
            if target == layer:
                continue
            target_index = LAYERS.index(target)
            if target_index > index:
                errors.append(f'{rel}: "{layer}" may not import the later layer "{target}"')
            elif target_index < index - 1:
                errors.append(f'{rel}: "{layer}" skips to "{target}"; it may only import "{LAYERS[index - 1]}"')
            elif len(path) > 2:
                errors.append(f'{rel}: import reaches inside "{target}"; import the layer package instead')

if errors:
    print("\n".join(errors), file=sys.stderr)
    print(f'\n{len(errors)} layer violation(s). Order: {" → ".join(LAYERS)}', file=sys.stderr)
    sys.exit(1)
print(f'python layers ok: {" → ".join(LAYERS)}')
