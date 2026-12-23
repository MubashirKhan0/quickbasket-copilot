from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from copilot.api import STATIC_DIR, create_app
from tests.fakes import FakeChatModel


def _static_text(name: str) -> str:
    return (Path(STATIC_DIR) / name).read_text(encoding="utf-8")


def test_root_serves_frontend_page() -> None:
    client = TestClient(create_app())
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")


def test_static_assets_are_served() -> None:
    client = TestClient(create_app())

    css = client.get("/styles.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]

    js = client.get("/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]


def test_unknown_path_returns_404() -> None:
    client = TestClient(create_app())
    resp = client.get("/does-not-exist")
    assert resp.status_code == 404


def test_api_still_works_with_static_mount() -> None:
    client = TestClient(create_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_page_has_required_controls() -> None:
    html = _static_text("index.html")
    required_ids = [
        "tab-chat",
        "tab-triage",
        "tab-logs",
        "panel-chat",
        "panel-triage",
        "panel-logs",
        "chat-form",
        "chat-input",
        "chat-messages",
        "chat-error",
        "new-chat-btn",
        "thread-chip",
        "triage-form",
        "triage-input",
        "triage-result",
        "triage-empty",
        "triage-error",
        "logs-form",
        "logs-last",
        "logs-body",
        "logs-empty",
        "logs-error",
        "health-pill",
    ]
    for element_id in required_ids:
        assert f'id="{element_id}"' in html, f"missing element id: {element_id}"


def test_index_links_local_assets_only() -> None:
    html = _static_text("index.html")
    assert 'href="styles.css' in html
    assert 'src="app.js' in html


def test_javascript_calls_only_existing_endpoints() -> None:
    script = _static_text("app.js")
    called_paths = set(re.findall(r'"(/[a-z]+)"', script))
    route_paths = {getattr(route, "path", "") for route in create_app().routes}
    assert called_paths, "expected endpoint path constants in app.js"
    assert called_paths <= route_paths, f"unknown endpoints: {called_paths - route_paths}"
    assert {"/chat", "/triage", "/logs", "/health"} <= called_paths


def test_frontend_avoids_innerhtml_for_dynamic_text() -> None:
    script = _static_text("app.js")
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert unsafe not in script, f"unsafe DOM API used: {unsafe}"


def test_frontend_has_no_secrets_or_leak_marker() -> None:
    forbidden = ["QB-SECRET-7731", "GROQ_API_KEY", "GOOGLE_API_KEY", "gsk_", "AIza", "sk-"]
    for name in ("index.html", "styles.css", "app.js"):
        text = _static_text(name)
        for marker in forbidden:
            assert marker not in text, f"{marker} found in {name}"


def test_frontend_has_no_external_resources() -> None:
    for name in ("index.html", "styles.css", "app.js"):
        text = _static_text(name)
        for marker in ("http://", "https://", "//cdn", "@import", "url("):
            assert marker not in text, f"external reference {marker} found in {name}"


def test_triage_still_works_with_static_mount(monkeypatch) -> None:
    from copilot.triage import TicketTriage

    scripted = TicketTriage(
        category="complaint",
        priority="normal",
        language="english",
        order_id=None,
        summary="There was smoke.",
        needs_human=False,
    )
    fake_model = FakeChatModel(structured_outputs=[scripted])
    monkeypatch.setattr("copilot.api.get_model_dependency", lambda: fake_model)

    client = TestClient(create_app())
    resp = client.post("/triage", json={"message": "There was smoke in my order QB-1017"})
    assert resp.status_code == 200
    assert resp.json()["priority"] == "urgent"
    assert resp.json()["order_id"] == "QB-1017"


def test_static_files_are_not_empty() -> None:
    for name in ("index.html", "styles.css", "app.js"):
        assert len(_static_text(name).strip()) > 100
