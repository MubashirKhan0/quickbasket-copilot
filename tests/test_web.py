from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from copilot.api import create_app
from copilot.customer_agent import load_customers
from copilot.store import Store
from copilot.tickets import TicketDesk
from tests.fakes import FakeChatModel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
ASSET_NAMES = ("index.html", "styles.css", "app.js")
TALK_TO_PERSON_MESSAGE = "I want to talk to a person"


def _web_text(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def _element_tag(html: str, element_id: str) -> str:
    pattern = rf'<[^>]*\bid="{re.escape(element_id)}"[^>]*>'
    match = re.search(pattern, html)
    assert match is not None, f"missing element id: {element_id}"
    return match.group(0)


def test_W8_customer_page_served_at_web_and_staff_page_stays_at_root() -> None:
    client = TestClient(create_app())

    web = client.get("/web/")
    assert web.status_code == 200
    assert web.headers["content-type"].startswith("text/html")
    assert 'id="login-view"' in web.text
    assert 'id="login-form"' in web.text

    css = client.get("/web/styles.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]

    js = client.get("/web/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]

    assert client.get("/web/missing.txt").status_code == 404

    # The Phase 1 staff page stays at / and is not replaced by the customer page.
    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers["content-type"]
    assert 'id="tab-chat"' in root.text
    assert 'id="login-view"' not in root.text


def test_W1_W2_W5_W6_W7_page_has_required_controls_and_text() -> None:
    html = _web_text("index.html")

    required_ids = [
        "login-view",
        "login-form",
        "customer-id",
        "last4",
        "login-submit",
        "login-error",
        "demo-account",
        "demo-apply",
        "app-view",
        "customer-name",
        "my-tickets-btn",
        "new-chat-btn",
        "logout-btn",
        "chat-view",
        "chat-messages",
        "chat-form",
        "chat-input",
        "chat-send",
        "typing-indicator",
        "talk-to-person-btn",
        "chat-error",
        "tickets-view",
        "tickets-list",
        "tickets-empty",
        "tickets-error",
        "back-to-chat-btn",
    ]
    for element_id in required_ids:
        _element_tag(html, element_id)

    # Initial state: login visible, app hidden, chat visible, tickets hidden.
    assert "hidden" not in _element_tag(html, "login-view")
    assert "hidden" in _element_tag(html, "app-view")
    assert "hidden" in _element_tag(html, "tickets-view")
    assert "hidden" in _element_tag(html, "typing-indicator")
    assert "hidden" in _element_tag(html, "login-error")
    assert "hidden" in _element_tag(html, "chat-error")
    assert "hidden" in _element_tag(html, "tickets-error")

    for label in (
        "Customer ID",
        "Last 4",
        "Log in",
        "Send",
        "My tickets",
        "New chat",
        "Log out",
        "Talk to a person",
        "Back to chat",
    ):
        assert label.lower() in html.lower(), f"missing label: {label}"
    for demo_name in ("Ayesha Siddiqui", "Bilal Ahmed", "Sana Tariq"):
        assert demo_name in html
    assert "typing" in html.lower()

    for label_for in ("customer-id", "last4", "chat-input"):
        assert f'for="{label_for}"' in html


def test_W3_W4_W5_script_renders_sources_tickets_and_ticket_fields() -> None:
    js = _web_text("app.js")

    for token in (
        "sources",
        "ticket_id",
        "status",
        "summary",
        "order_id",
        "staff_reply",
        "No reply yet",
        "createElement",
        "textContent",
        "replaceChildren",
    ):
        assert token in js, f"app.js is missing {token!r}"

    # Ticket and source text must be put in the page without HTML injection.
    assert 'appendChild(el("li", "source-item"' in js
    assert "ticket.ticket_id" in js
    assert "ticket.status" in js


def test_W1_W2_W6_W7_script_uses_existing_api_endpoints_and_auth() -> None:
    js = _web_text("app.js")

    required_paths = {"/api/login", "/api/logout", "/api/chat", "/api/tickets"}
    called_paths = set(re.findall(r'["\'](/api/[a-z]+)["\']', js))
    route_paths = {getattr(route, "path", "") for route in create_app().routes}
    assert called_paths == required_paths, f"unexpected endpoint calls: {called_paths}"
    assert called_paths <= route_paths, f"unknown endpoints: {called_paths - route_paths}"

    for token in (
        "Authorization",
        "Bearer",
        "customer_id",
        "last4",
        "chat_id",
        "message",
        "state.token",
        TALK_TO_PERSON_MESSAGE,
        "disabled",
        "typing-indicator",
    ):
        assert token in js, f"app.js is missing {token!r}"


def test_W7_script_handles_new_chat_logout_and_session_expiry() -> None:
    js = _web_text("app.js")

    assert "/api/logout" in js
    assert "status === 401" in js
    assert "session has expired" in js.lower()
    assert "replaceChildren" in js
    assert "makeChatId" in js
    assert 'state.token = ""' in js
    assert 'state.chatId = ""' in js


def test_W5_tickets_view_uses_only_safe_fields_and_reply_fallback() -> None:
    js = _web_text("app.js")

    for field in ("ticket_id", "status", "summary", "order_id", "staff_reply"):
        assert field in js
    assert "No reply yet" in js

    for private_field in ("internal_notes", "internal_note", "assigned_to", "staff_notes"):
        assert private_field not in js


def test_W8_web_assets_have_no_secrets_external_resources_or_unsafe_dom() -> None:
    unsafe_tokens = (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "localStorage",
        "sessionStorage",
    )
    secret_markers = (
        "QB-SECRET-7731",
        "GROQ_API_KEY",
        "GOOGLE_API_KEY",
        "PINECONE_API_KEY",
        "gsk_",
        "AIza",
    )
    external_tokens = ("http://", "https://", "//cdn", "@import", "url(")

    for name in ASSET_NAMES:
        text = _web_text(name)
        lower = text.lower()
        for token in unsafe_tokens:
            assert token.lower() not in lower, f"unsafe token {token!r} found in {name}"
        for marker in secret_markers:
            assert marker not in text, f"secret marker {marker!r} found in {name}"
        assert not re.search(r"\bsk-[A-Za-z0-9]{8,}", text), f"API key-like value found in {name}"
        for token in external_tokens:
            assert token.lower() not in lower, f"external token {token!r} found in {name}"


def test_W8_mobile_viewport_and_responsive_css() -> None:
    html = _web_text("index.html")
    css = _web_text("styles.css")

    assert 'name="viewport"' in html
    assert "width=device-width" in html
    assert "initial-scale=1" in html

    assert "[hidden]" in css
    assert "display: none !important" in css
    assert "@media" in css
    assert "max-width:" in css
    assert "width: 100%" in css
    assert "flex-wrap: wrap" in css
    assert "overflow-wrap: anywhere" in css


def test_W8_page_assets_link_only_local_files() -> None:
    html = _web_text("index.html")

    assert 'href="styles.css"' in html
    assert 'src="app.js"' in html
    assert "<script" in html
    assert "<link" in html
    for name in ASSET_NAMES:
        assert len(_web_text(name).strip()) > 100


def test_W6_talk_to_person_phrase_creates_asked_for_human_ticket_via_api(
    tmp_path: Path,
) -> None:
    model = FakeChatModel(["I have let our team know. They will help you shortly."])
    desk = TicketDesk(":memory:")
    app = create_app(
        model=model,
        store=Store(today="2026-12-21"),
        desk=desk,
        search=object(),
        customers=load_customers(PROJECT_ROOT / "data" / "customers.json"),
        log_path=tmp_path / "copilot.jsonl",
        frontend_origin="",
    )
    client = TestClient(app)

    login = client.post("/api/login", json={"customer_id": "C-101", "last4": "4567"})
    assert login.status_code == 200
    token = login.json()["token"]

    resp = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"chat_id": "talk-to-person", "message": TALK_TO_PERSON_MESSAGE},
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert "Ticket T-0001 (open)." in data["reply"]

    ticket = desk.get("T-0001")
    assert ticket is not None
    assert ticket["customer_id"] == "C-101"
    assert ticket["reason"] == "asked_for_human"
