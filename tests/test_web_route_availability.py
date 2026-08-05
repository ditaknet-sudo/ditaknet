"""Regression tests for routes required by authentication redirects."""

from pathlib import Path

from ditaknet.web.system_activity_routes import router as activity_router
from ditaknet.web.routes import router


def test_web_login_routes_are_registered() -> None:
    methods_by_path: dict[str, set[str]] = {}
    for route in router.routes:
        if hasattr(route, "methods"):
            methods_by_path.setdefault(route.path, set()).update(route.methods or set())

    assert {"GET", "POST"} <= methods_by_path["/login"]


def test_legacy_system_health_route_redirect_is_registered() -> None:
    paths = {route.path for route in activity_router.routes}

    assert "/system/health" in paths
    assert "/system/activity" in paths


def test_dashboard_uses_registered_system_activity_page() -> None:
    template = (
        Path(__file__).parents[1] / "ditaknet" / "templates" / "dashboard.html"
    ).read_text(encoding="utf-8")

    assert 'href="/system/activity"' in template
    assert 'href="/system/health"' not in template
