from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from copilot.api import STATIC_DIR, create_app
from copilot.customer_agent import load_customers
from copilot.store import Store
from copilot.tickets import TicketDesk
from tests.fakes import FakeChatModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"


def _static_text(name: str) -> str:
    return (Path(STATIC_DIR) / name).read_text(encoding="utf-8")


def _make_client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "unified-login.db"))
    app = create_app(
        model=FakeChatModel([]),
        store=Store(today="2026-12-21"),
        desk=TicketDesk(":memory:"),
        search=object(),
        customers=load_customers(PROJECT_ROOT / "data" / "customers.json"),
        log_path=tmp_path / "copilot.jsonl",
        frontend_origin="",
    )
    return TestClient(app)


def test_U1_root_serves_one_unified_login_for_customer_staff_and_admin() -> None:
    html = _static_text("index.html")

    assert html.count('id="staff-login-form"') == 1
    assert 'id="login-view"' not in html
    for expected in (
        "One login for everyone",
        "Username or Customer ID",
        '<label for="staff-password">Password</label>',
    ):
        assert expected in html, f"missing unified login text: {expected}"

    # Demo credentials must not be shown on the login page.
    for hidden_text in ("Demo credentials", "staff123", "admin123", "4567"):
        assert hidden_text not in html, f"login page should not show demo text: {hidden_text}"


def test_U2_unified_login_script_routes_customer_and_staff_accounts() -> None:
    js = _static_text("app.js")

    for token in (
        'customerLogin: "/api/login"',
        'staffLogin: "/staff/login"',
        "function isCustomerId",
        '"/web/#session="',
        "showTab(tabFromHash())",
        'state.staffRole === "admin" ? "admin" : "chat"',
    ):
        assert token in js, f"unified login script is missing {token!r}"

    # Staff/admin tabs must stay bound even if an admin logs in after a staff session.
    assert "allTabs.forEach" in js
    assert "!item.hidden" in js


def test_U3_customer_web_app_accepts_unified_login_handoff() -> None:
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")

    for token in (
        '"#session="',
        "function readHandoffSession",
        "function clearHandoffHash",
        "state.fromUnifiedLogin = true",
        "startSession(handoff)",
    ):
        assert token in js, f"customer web script is missing {token!r}"

    assert "sessionStorage" not in js
    assert "localStorage" not in js


def test_U4_login_endpoints_return_roles_for_all_three_account_types(
    tmp_path: Path, monkeypatch
) -> None:
    client = _make_client(tmp_path, monkeypatch)

    staff = client.post("/staff/login", json={"username": "staff", "password": "staff123"})
    assert staff.status_code == 200
    assert staff.json()["role"] == "staff"

    admin = client.post("/staff/login", json={"username": "admin", "password": "admin123"})
    assert admin.status_code == 200
    assert admin.json()["role"] == "admin"

    customer = client.post("/api/login", json={"customer_id": "C-101", "last4": "4567"})
    assert customer.status_code == 200
    data = customer.json()
    assert data["token"]
    assert data["customer_id"] == "C-101"
    assert data["name"]

    me = client.get("/staff/me", headers={"Authorization": f"Bearer {admin.json()['token']}"})
    assert me.status_code == 200
    assert me.json()["role"] == "admin"


def test_U5_phase1_routes_remain_registered_with_unified_login(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "routes.db"))
    app = create_app()
    route_paths = {getattr(route, "path", "") for route in app.routes}

    required = {
        "/health",
        "/chat",
        "/triage",
        "/logs",
        "/staff/login",
        "/staff/me",
        "/api/login",
        "/api/chat",
        "/api/tickets",
        "/web",
        "",
    }
    assert required <= route_paths, f"missing routes: {required - route_paths}"
