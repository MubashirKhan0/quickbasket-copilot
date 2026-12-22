# Plan: Frontend

- Spec: specs/06-frontend/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Add a small static single-page app inside `copilot/static/` and serve it from the existing FastAPI app with Starlette's `StaticFiles` (already installed through FastAPI — no new dependency). API routes stay first in the route order; the static mount is added last at `/` with `html=True` so `/` returns `index.html` and unknown paths return 404. The page uses `fetch` against the same origin: `/chat`, `/triage`, `/logs`, `/health`.

The browser only renders data. All decisions (guardrails, priority rules, refunds, masking) stay on the server. Dynamic text is written with `textContent`/DOM nodes, never `innerHTML`, so model replies and log lines cannot inject markup. Tabs are also controlled by the URL hash (`#chat`, `#triage`, `#logs`) so a section can be linked directly.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/static/index.html` | new | Staff page: header with health status, three tab sections (chat, triage, logs), forms with stable element IDs |
| `copilot/static/styles.css` | new | Small local stylesheet: layout, badges, urgent highlight, message bubbles, no external fonts |
| `copilot/static/app.js` | new | Vanilla JS: tab switching, chat send/new-chat, triage submit, logs load, error display, health check |
| `copilot/static/favicon.svg` | new | Local favicon so browsers do not request a missing `/favicon.ico` |
| `copilot/api.py` | changed | Mount `StaticFiles` at `/` after API routes; keep `DEFAULT_LOG_PATH` and endpoints unchanged |
| `tests/test_frontend.py` | new | Offline tests: static files served, required element IDs present, JS only calls existing endpoints, untrusted-text rule (no `innerHTML` for dynamic text), no secrets |
| `README.md` | changed | Tick frontend bonus and document the page |

## 3. Data
No new data or storage. The page keeps one chat thread ID in a JavaScript variable for the current browser session only. Logs are read through `GET /logs?last=N`.

Request shapes (existing API):
```json
POST /chat    { "message": "...", "thread_id": "optional" }
POST /triage  { "message": "..." }
GET  /logs?last=20
GET  /health
```

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `sendChat()` | chat textarea value | appends staff message and reply | sends `thread_id` only after the first reply |
| `startNewChat()` | none | clears conversation | resets stored thread ID |
| `runTriage()` | triage textarea value | renders triage card | refuses empty input client-side |
| `loadLogs()` | `last` number input | renders log rows | shows "no events" when list is empty |
| `showError(section, message)` | section id, text | visible error box | maps 400/404/500 to readable text |
| `checkHealth()` | none | header status dot | shows offline state when fetch fails |
| `addText(parent, tag, text)` | parent, tag, text | new element | uses `textContent` only |

## 5. Screens
One page, three tabs:

```text
+--------------------------------------------------------------+
| QuickBasket Support Copilot            [status: online]       |
| [Chat] [Triage] [Logs]                                        |
+--------------------------------------------------------------+
| Chat tab                                                     |
|  thread: api-xxxx            [New chat]                      |
|  +--------------------------------------------------------+  |
|  | Staff: Where is my order QB-1005?                      |  |
|  | Copilot: Your order is out for delivery ...            |  |
|  | tools: get_order                                       |  |
|  +--------------------------------------------------------+  |
|  [ type a message ........................ ] [Send]          |
+--------------------------------------------------------------+
| Triage tab                                                   |
|  [ message ................................ ] [Triage]        |
|  category: complaint   priority: URGENT   language: english  |
|  order: QB-1008   human needed: yes                          |
|  summary: ...                                                |
+--------------------------------------------------------------+
| Logs tab                                                     |
|  last [20] [Refresh]                                         |
|  time | event | thread | details                             |
+--------------------------------------------------------------+
```

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_root_serves_frontend_page` | `GET /` returns 200 HTML with the three section IDs | tests/test_frontend.py |
| `test_static_assets_are_served` | `styles.css` and `app.js` return 200 with expected content types | tests/test_frontend.py |
| `test_page_has_required_controls` | chat/triage/logs forms, new-chat button and status element exist | tests/test_frontend.py |
| `test_javascript_calls_only_existing_endpoints` | every fetch path in `app.js` exists in the FastAPI route table | tests/test_frontend.py |
| `test_frontend_avoids_innerhtml_for_dynamic_text` | `app.js` does not use `innerHTML` | tests/test_frontend.py |
| `test_frontend_has_no_secrets_or_leak_marker` | no API key patterns, `.env` values or leak marker in static files | tests/test_frontend.py |
| `test_frontend_has_no_external_resources` | no `http://`/`https://` asset references, no CDN | tests/test_frontend.py |
| `test_api_still_works_with_static_mount` | `/health` and `/triage` still work after mounting | tests/test_frontend.py |
| `test_unknown_path_returns_404` | unknown path is not swallowed by the mount | tests/test_frontend.py |

## 7. Risks
- Route order: mounting `/` too early would shadow API routes, so the mount must be added after all API routes.
- Static directory path must be resolved from the module file, not the current working directory, so tests and CLI runs work from any folder.
- `html=True` mounts can return `index.html` for unknown paths on some Starlette versions; the plan adds a test to pin the 404 behaviour.
- Cache headers: browsers may cache `app.js`; a simple version query in the script tag avoids stale files during development.
- No new packages: `StaticFiles` ships with Starlette, which FastAPI already brings.
