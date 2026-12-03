"""AST checks that every public-facing route passes the site-access gate on login-only installs."""

import ast
from pathlib import Path

APPS_DIR = Path(__file__).resolve().parents[1] / "apps"
CONTROLLER_DIRS = (APPS_DIR / "_default" / "controllers", APPS_DIR / "private" / "controllers")

# These decorators include the site-access gate (common) or already require an admin or supplier login.
GATED_DECORATORS = {"common", "admin", "admin_or_supplier"}

# Routes that deliberately skip the gate. Every entry needs a reason.
UNGATED_ROUTES = {
    "methods": "only redirects to the gated FAQ page",
    "method_redirect": "only redirects to the gated method detail page",
    "robots_txt": "crawlers must read it, it reveals no content",
    "healthcheck": "monitoring and Docker health checks run without a login",
    "jwks": "Edu-V authorization servers fetch our public keys without a login",
    "flush_runtime_coverage": "test coverage endpoint, only registered while measuring coverage",
    "development_5xx": "only registered when STATE_OF_DEVELOPMENT is ONT",
    "entree_mock_authorize": "part of the login flow, only registered with ENTREE_FAKE",
    "cleanup_mock_users": "browser-test helper, only registered with PYTEST_MOCK_EMAIL_DOMAIN",
}


def _decorator_name(node: ast.expr) -> str | None:
    """Return the dotted name for a decorator expression."""
    target = node.func if isinstance(node, ast.Call) else node
    parts: list[str] = []

    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value

    if isinstance(target, ast.Name):
        parts.append(target.id)
        return ".".join(reversed(parts))

    return None


def _uses_site_access_fixtures(decorator: ast.expr) -> bool:
    """Return whether an `@action.uses(...)` decorator unpacks `site_access_fixtures()`."""
    if not isinstance(decorator, ast.Call) or _decorator_name(decorator) != "action.uses":
        return False

    return any(
        isinstance(arg, ast.Starred)
        and isinstance(arg.value, ast.Call)
        and _decorator_name(arg.value) == "site_access_fixtures"
        for arg in decorator.args
    )


def _route_handlers(controller_path: Path) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return every function in a controller that declares at least one route, also inside `if` blocks."""
    module = ast.parse(controller_path.read_text(), filename=str(controller_path))
    return [
        node
        for node in ast.walk(module)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(_decorator_name(decorator) == "action" for decorator in node.decorator_list)
    ]


def _is_gated(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return whether the route uses a gated decorator or unpacks the gate itself."""
    return any(
        _decorator_name(decorator) in GATED_DECORATORS or _uses_site_access_fixtures(decorator)
        for decorator in node.decorator_list
    )


def test_routes_pass_the_site_access_gate() -> None:
    """A new route must use `common()`, an admin fixture, `site_access_fixtures()`, or be listed with a reason."""
    ungated: list[str] = []

    for controller_dir in CONTROLLER_DIRS:
        for controller_path in sorted(controller_dir.glob("*.py")):
            for node in _route_handlers(controller_path):
                if _is_gated(node) or node.name in UNGATED_ROUTES:
                    continue
                ungated.append(f"{controller_path.relative_to(APPS_DIR)}:{node.lineno} {node.name}")

    assert not ungated, "Routes that skip the site-access gate:\n" + "\n".join(ungated)


def test_ungated_routes_still_exist() -> None:
    """Stale allowlist entries would silently exempt a future route with the same name."""
    handler_names = {
        node.name
        for controller_dir in CONTROLLER_DIRS
        for controller_path in controller_dir.glob("*.py")
        for node in _route_handlers(controller_path)
    }

    assert not set(UNGATED_ROUTES) - handler_names
