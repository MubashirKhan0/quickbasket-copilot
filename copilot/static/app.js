"use strict";

(function () {
  const API = {
    customerLogin: "/api/login",
    staffLogin: "/staff/login",
    staffLogout: "/staff/logout",
    staffMe: "/staff/me",
    chat: "/staff/chat",
    triage: "/staff/triage",
    logs: "/staff/logs",
    health: "/health",
    legacyChat: "/chat",
    legacyTriage: "/triage",
    legacyLogs: "/logs",
  };

  const MAX_MESSAGE_CHARS = 1000;
  const MAX_LOG_ROWS = 1000;
  const HEALTH_INTERVAL_MS = 20000;

  const state = {
    staffToken: sessionStorage.getItem("quickbasket_staff_token") || "",
    staffRole: sessionStorage.getItem("quickbasket_staff_role") || "",
    threadId: null,
    chatBusy: false,
    triageBusy: false,
    logsBusy: false,
    logsLoaded: false,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function addText(parent, tag, text) {
    const node = el(tag, "", text);
    parent.appendChild(node);
    return node;
  }

  function showError(target, message) {
    target.textContent = message;
    target.hidden = false;
  }

  function hideError(target) {
    target.textContent = "";
    target.hidden = true;
  }

  function describeError(status, detail) {
    const text = typeof detail === "string" && detail ? detail : "unexpected error";
    if (status === 400) {
      if (text === "empty") {
        return "Message is empty. Type a message first.";
      }
      if (text === "too_long") {
        return "Message is too long (maximum " + MAX_MESSAGE_CHARS + " characters). Please shorten it.";
      }
      if (text === "jailbreak") {
        return "Blocked by the jailbreak guardrail. This message cannot be processed.";
      }
      return "Request rejected: " + text;
    }
    if (status === 404) {
      return "This chat thread no longer exists on the server. A new chat will start on your next message.";
    }
    if (status === 422) {
      return "Request was not valid. Check the message field and try again.";
    }
    if (status >= 500) {
      return "Server error: " + text + ". Check the server configuration and try again.";
    }
    return "Request failed (" + status + "): " + text;
  }

  async function readError(response) {
    let detail = "";
    try {
      const data = await response.json();
      if (data && typeof data.detail === "string") {
        detail = data.detail;
      }
    } catch (err) {
      detail = "";
    }
    return describeError(response.status, detail);
  }

  const NETWORK_ERROR =
    "Cannot reach the server. Start it with: uv run python -m copilot.api";

  function staffHeaders(extra) {
    const headers = Object.assign({}, extra || {});
    if (state.staffToken) {
      headers.Authorization = "Bearer " + state.staffToken;
    }
    return headers;
  }

  function showStaffLogin(message) {
    state.staffToken = "";
    state.staffRole = "";
    sessionStorage.removeItem("quickbasket_staff_token");
    sessionStorage.removeItem("quickbasket_staff_role");
    if (window.location.hash && window.history && typeof window.history.replaceState === "function") {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    $("staff-login-view").hidden = false;
    $("staff-shell").hidden = true;
    const error = $("staff-login-error");
    if (message) {
      showError(error, message);
    } else {
      hideError(error);
    }
  }

  function showStaffShell() {
    $("staff-login-view").hidden = true;
    $("staff-shell").hidden = false;
  }

  function applyStaffRole(role) {
    const normalizedRole = role === "admin" ? "admin" : "staff";
    state.staffRole = normalizedRole;
    sessionStorage.setItem("quickbasket_staff_role", normalizedRole);

    const badge = $("role-badge");
    const adminTab = $("tab-admin");
    const tagline = $("console-tagline");
    const title = $("console-title");
    if (badge) {
      badge.textContent = normalizedRole;
      badge.hidden = false;
    }
    if (adminTab) {
      adminTab.hidden = normalizedRole !== "admin";
    }
    if (tagline) {
      tagline.textContent =
        normalizedRole === "admin"
          ? "Administrator console for support operations"
          : "Staff console for orders, products, refunds and triage";
    }
    if (title) {
      title.textContent = normalizedRole === "admin" ? "Admin Console" : "Support Copilot";
    }
  }

  function isCustomerId(value) {
    return /^C-\d+$/i.test(value);
  }

  function errorDetail(data, fallback) {
    return data && typeof data.detail === "string" && data.detail ? data.detail : fallback;
  }

  async function loginCustomer(customerId, last4) {
    if (!/^\d{4}$/.test(last4)) {
      throw new Error("Enter the last 4 digits of the phone number on your account.");
    }
    const response = await fetch(API.customerLogin, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customer_id: customerId, last4: last4 }),
    });
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (!response.ok || !data.token) {
      throw new Error(errorDetail(data, "Wrong customer ID or digits."));
    }
    const handoff = encodeURIComponent(JSON.stringify({
      token: data.token,
      customer_id: data.customer_id || customerId,
      name: data.name || "",
    }));
    window.location.href = "/web/#session=" + handoff;
  }

  async function loginStaff(username, password) {
    const response = await fetch(API.staffLogin, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: username, password: password }),
    });
    const data = await response.json();
    if (!response.ok || !data.token) {
      throw new Error(errorDetail(data, "Invalid username or password."));
    }
    state.staffToken = data.token;
    sessionStorage.setItem("quickbasket_staff_token", data.token);
    applyStaffRole(data.role);
    showStaffShell();
    initAuthenticatedShell();
    showTab(tabFromHash());
  }

  async function handleUnifiedLogin(event) {
    event.preventDefault();
    const identifier = $("staff-username").value.trim();
    const secret = $("staff-password").value;
    const errorBox = $("staff-login-error");
    if (!identifier || !secret) {
      showError(errorBox, "Enter your username or Customer ID and password or last 4 digits.");
      return;
    }
    const submit = $("staff-login-submit");
    submit.disabled = true;
    hideError(errorBox);
    try {
      if (isCustomerId(identifier)) {
        await loginCustomer(identifier.toUpperCase(), secret.trim());
        return;
      }
      await loginStaff(identifier, secret);
    } catch (error) {
      showError(errorBox, error.message || "Unable to sign in.");
    } finally {
      submit.disabled = false;
    }
  }

  async function handleStaffLogout() {
    try {
      await fetch(API.staffLogout, { method: "POST", headers: staffHeaders() });
    } catch (error) {
      // Clear local session regardless of network result.
    }
    showStaffLogin("");
  }

  async function verifyStaffSession() {
    if (!state.staffToken) {
      showStaffLogin("");
      return;
    }
    try {
      const response = await fetch(API.staffMe, { headers: staffHeaders() });
      if (!response.ok) {
        showStaffLogin("Your staff session expired. Sign in again.");
        return;
      }
      const data = await response.json();
      applyStaffRole(data.role);
      showStaffShell();
      initAuthenticatedShell();
      showTab(tabFromHash());
    } catch (error) {
      showStaffLogin(NETWORK_ERROR);
    }
  }

  /* ---------------- Tabs ---------------- */

  const TAB_NAMES = ["chat", "triage", "logs", "admin"];

  function tabFromHash() {
    const name = (window.location.hash || "").replace("#", "");
    if (name === "admin" && state.staffRole !== "admin") {
      return "chat";
    }
    if (TAB_NAMES.indexOf(name) !== -1) {
      return name;
    }
    return state.staffRole === "admin" ? "admin" : "chat";
  }

  function showTab(name, updateHash) {
    const tabs = document.querySelectorAll(".tab");
    tabs.forEach(function (tab) {
      const active = tab.dataset.tab === name;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.tabIndex = active ? 0 : -1;
      const panel = $("panel-" + tab.dataset.tab);
      if (panel) {
        panel.hidden = !active;
        panel.classList.toggle("is-active", active);
      }
    });
    if (updateHash !== false && window.location.hash !== "#" + name) {
      window.history.replaceState(null, "", "#" + name);
    }
    if (name === "logs" && !state.logsLoaded) {
      loadLogs();
    }
  }

  function initTabs() {
    const allTabs = Array.from(document.querySelectorAll(".tab"));
    allTabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        showTab(tab.dataset.tab);
      });
      tab.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") {
          return;
        }
        const visibleTabs = allTabs.filter(function (item) {
          return !item.hidden;
        });
        const index = visibleTabs.indexOf(tab);
        if (index === -1) {
          return;
        }
        event.preventDefault();
        const next =
          event.key === "ArrowRight"
            ? (index + 1) % visibleTabs.length
            : (index - 1 + visibleTabs.length) % visibleTabs.length;
        visibleTabs[next].focus();
        showTab(visibleTabs[next].dataset.tab);
      });
    });
  }

  /* ---------------- Health ---------------- */

  async function checkHealth() {
    const pill = $("health-pill");
    const label = $("health-text");
    if (!pill || !label) {
      return;
    }
    try {
      const response = await fetch(API.health);
      if (response.ok) {
        pill.classList.add("status-online");
        label.textContent = "Server online";
      } else {
        pill.classList.remove("status-online");
        label.textContent = "Server error";
      }
    } catch (err) {
      pill.classList.remove("status-online");
      label.textContent = "Server offline";
    }
  }

  /* ---------------- Chat ---------------- */

  const SUGGESTIONS = [
    "Where is my order QB-1005?",
    "Do you have basmati rice?",
    "Is order QB-1001 eligible for a refund?",
  ];

  function setThreadChip() {
    const chip = $("thread-chip");
    if (!chip) {
      return;
    }
    chip.textContent = state.threadId ? state.threadId : "New thread";
    chip.title = state.threadId ? "Thread ID: " + state.threadId : "New thread";
  }

  function renderEmptyChat() {
    const box = $("chat-messages");
    if (!box) {
      return;
    }
    box.textContent = "";
    const wrap = el("div", "empty-chat");
    addText(
      wrap,
      "p",
      "Assalam-o-Alaikum! Ask about an order, product, delivery or refund, and I will prepare a reply for staff."
    );
    const row = el("div", "chip-row");
    SUGGESTIONS.forEach(function (text) {
      const btn = el("button", "suggestion-btn", text);
      btn.type = "button";
      btn.addEventListener("click", function () {
        const input = $("chat-input");
        input.value = text;
        input.focus();
      });
      row.appendChild(btn);
    });
    wrap.appendChild(row);
    box.appendChild(wrap);
  }

  function scrollChatToBottom() {
    const box = $("chat-messages");
    if (box) {
      box.scrollTop = box.scrollHeight;
    }
  }

  function appendMessage(role, text, tools) {
    const box = $("chat-messages");
    const placeholder = box.querySelector(".empty-chat");
    if (placeholder) {
      placeholder.remove();
    }
    const wrap = el("div", "msg msg-" + role);
    const bubble = el("div", "msg-bubble", text);
    wrap.appendChild(bubble);
    if (Array.isArray(tools) && tools.length > 0) {
      const meta = el("div", "msg-meta");
      addText(meta, "span", "Tools used:");
      tools.forEach(function (tool) {
        addText(meta, "span", tool).className = "tool-chip";
      });
      wrap.appendChild(meta);
    }
    box.appendChild(wrap);
    scrollChatToBottom();
  }

  function appendTyping() {
    const box = $("chat-messages");
    const wrap = el("div", "msg msg-copilot");
    wrap.id = "typing-indicator";
    const bubble = el("div", "typing");
    const dots = el("span", "typing-dots");
    dots.appendChild(el("span"));
    dots.appendChild(el("span"));
    dots.appendChild(el("span"));
    bubble.appendChild(dots);
    addText(bubble, "span", "Thinking…");
    wrap.appendChild(bubble);
    box.appendChild(wrap);
    scrollChatToBottom();
  }

  function removeTyping() {
    const node = $("typing-indicator");
    if (node) {
      node.remove();
    }
  }

  function setChatBusy(busy) {
    state.chatBusy = busy;
    const button = $("chat-send");
    const label = $("chat-send-label");
    const input = $("chat-input");
    if (button) {
      button.disabled = busy;
    }
    if (label) {
      label.textContent = busy ? "Sending…" : "Send";
    }
    if (input) {
      input.disabled = busy;
    }
  }

  async function sendChat(event) {
    if (event) {
      event.preventDefault();
    }
    if (state.chatBusy) {
      return;
    }
    const input = $("chat-input");
    const errorBox = $("chat-error");
    const text = (input.value || "").trim();
    hideError(errorBox);
    if (!text) {
      showError(errorBox, "Type a message first.");
      return;
    }
    if (text.length > MAX_MESSAGE_CHARS) {
      showError(errorBox, "Message is too long (maximum " + MAX_MESSAGE_CHARS + " characters).");
      return;
    }

    setChatBusy(true);
    appendMessage("staff", text, []);
    input.value = "";
    appendTyping();

    const payload = { message: text };
    if (state.threadId) {
      payload.thread_id = state.threadId;
    }

    try {
      const response = await fetch(API.chat, {
        method: "POST",
        headers: staffHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        if (response.status === 404) {
          state.threadId = null;
          setThreadChip();
        }
        showError(errorBox, await readError(response));
        return;
      }
      const data = await response.json();
      state.threadId = data.thread_id || state.threadId;
      setThreadChip();
      appendMessage(
        "copilot",
        data.reply || "(empty reply)",
        data.tools_used || []
      );
    } catch (err) {
      showError(errorBox, NETWORK_ERROR);
    } finally {
      removeTyping();
      setChatBusy(false);
      if (input) {
        input.focus();
      }
    }
  }

  function startNewChat() {
    state.threadId = null;
    setThreadChip();
    hideError($("chat-error"));
    renderEmptyChat();
    const input = $("chat-input");
    if (input) {
      input.value = "";
      input.focus();
    }
  }

  function initChat() {
    renderEmptyChat();
    const form = $("chat-form");
    if (form) {
      form.addEventListener("submit", sendChat);
    }
    const input = $("chat-input");
    if (input) {
      input.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          sendChat();
        }
      });
    }
    const newChat = $("new-chat-btn");
    if (newChat) {
      newChat.addEventListener("click", startNewChat);
    }
  }

  /* ---------------- Triage ---------------- */

  function setTriageBusy(busy) {
    state.triageBusy = busy;
    const button = $("triage-submit");
    const label = $("triage-submit-label");
    const input = $("triage-input");
    if (button) {
      button.disabled = busy;
    }
    if (label) {
      label.textContent = busy ? "Triaging…" : "Triage message";
    }
    if (input) {
      input.disabled = busy;
    }
  }

  function priorityClass(priority) {
    if (priority === "urgent") {
      return "badge badge-danger";
    }
    if (priority === "high") {
      return "badge badge-warn";
    }
    if (priority === "normal") {
      return "badge badge-success";
    }
    return "badge badge-neutral";
  }

  function renderTriage(data) {
    $("triage-empty").hidden = true;
    $("triage-result").hidden = false;
    $("triage-category").textContent = data.category || "—";
    const priority = data.priority || "—";
    const priorityBadge = $("triage-priority");
    priorityBadge.textContent = priority;
    priorityBadge.className = priorityClass(priority);
    $("triage-language").textContent = data.language || "—";
    $("triage-order-id").textContent = data.order_id || "Not found";
    const humanBadge = $("triage-needs-human");
    if (data.needs_human) {
      humanBadge.textContent = "Yes — needs a human";
      humanBadge.className = "badge badge-warn";
    } else {
      humanBadge.textContent = "No";
      humanBadge.className = "badge badge-success";
    }
    $("triage-summary").textContent = data.summary || "—";
  }

  async function runTriage(event) {
    if (event) {
      event.preventDefault();
    }
    if (state.triageBusy) {
      return;
    }
    const input = $("triage-input");
    const errorBox = $("triage-error");
    const text = (input.value || "").trim();
    hideError(errorBox);
    if (!text) {
      showError(errorBox, "Type a customer message first.");
      return;
    }
    if (text.length > MAX_MESSAGE_CHARS) {
      showError(errorBox, "Message is too long (maximum " + MAX_MESSAGE_CHARS + " characters).");
      return;
    }

    setTriageBusy(true);
    try {
      const response = await fetch(API.triage, {
        method: "POST",
        headers: staffHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ message: text }),
      });
      if (!response.ok) {
        showError(errorBox, await readError(response));
        return;
      }
      renderTriage(await response.json());
    } catch (err) {
      showError(errorBox, NETWORK_ERROR);
    } finally {
      setTriageBusy(false);
    }
  }

  function initTriage() {
    const form = $("triage-form");
    if (form) {
      form.addEventListener("submit", runTriage);
    }
    document.querySelectorAll(".chip-btn").forEach(function (chip) {
      chip.addEventListener("click", function () {
        const input = $("triage-input");
        input.value = chip.dataset.example || "";
        input.focus();
      });
    });
  }

  /* ---------------- Logs ---------------- */

  function formatTime(value) {
    if (typeof value !== "string") {
      return "—";
    }
    return value.replace("T", " ").slice(0, 19);
  }

  function eventBadgeClass(eventName) {
    const name = String(eventName || "");
    if (name === "guardrail_blocked" || name.indexOf("error") !== -1 || name.indexOf("blocked") !== -1) {
      return "badge badge-danger";
    }
    if (name === "tool_call") {
      return "badge badge-info";
    }
    if (name === "message_out") {
      return "badge badge-success";
    }
    if (name === "message_in") {
      return "badge badge-neutral";
    }
    return "badge badge-neutral";
  }

  function detailsText(event) {
    const skip = { time: true, level: true, event: true, thread_id: true };
    const parts = [];
    Object.keys(event).forEach(function (key) {
      if (skip[key]) {
        return;
      }
      const value = event[key];
      const shown = typeof value === "string" ? value : JSON.stringify(value);
      parts.push(key + "=" + shown);
    });
    return parts.join(" ");
  }

  function renderLogs(events) {
    const body = $("logs-body");
    const empty = $("logs-empty");
    const wrap = document.querySelector(".table-wrap");
    body.textContent = "";
    if (!events.length) {
      empty.hidden = false;
      if (wrap) {
        wrap.hidden = true;
      }
      return;
    }
    empty.hidden = true;
    if (wrap) {
      wrap.hidden = false;
    }
    events.forEach(function (event) {
      const row = document.createElement("tr");
      addText(row, "td", formatTime(event.time)).className = "log-time";
      const eventCell = document.createElement("td");
      const badge = addText(eventCell, "span", event.event || "event");
      badge.className = eventBadgeClass(event.event);
      row.appendChild(eventCell);
      addText(row, "td", event.thread_id || "—").className = "log-thread";
      addText(row, "td", detailsText(event)).className = "log-details";
      body.appendChild(row);
    });
  }

  function setLogsBusy(busy) {
    state.logsBusy = busy;
    const button = $("logs-refresh");
    const label = $("logs-refresh-label");
    if (button) {
      button.disabled = busy;
    }
    if (label) {
      label.textContent = busy ? "Loading…" : "Refresh";
    }
  }

  async function loadLogs(event) {
    if (event) {
      event.preventDefault();
    }
    if (state.logsBusy) {
      return;
    }
    const input = $("logs-last");
    const errorBox = $("logs-error");
    hideError(errorBox);
    let last = parseInt(input.value, 10);
    if (!Number.isFinite(last) || last < 1) {
      last = 20;
    }
    if (last > MAX_LOG_ROWS) {
      last = MAX_LOG_ROWS;
    }
    input.value = String(last);

    setLogsBusy(true);
    try {
      const response = await fetch(API.logs + "?last=" + encodeURIComponent(String(last)), {
        headers: staffHeaders(),
      });
      if (!response.ok) {
        showError(errorBox, await readError(response));
        return;
      }
      const data = await response.json();
      state.logsLoaded = true;
      renderLogs(Array.isArray(data.events) ? data.events : []);
    } catch (err) {
      showError(errorBox, NETWORK_ERROR);
    } finally {
      setLogsBusy(false);
    }
  }

  function initLogs() {
    const form = $("logs-form");
    if (form) {
      form.addEventListener("submit", loadLogs);
    }
  }

  /* ---------------- Start ---------------- */

  let authenticatedShellInitialized = false;

  function initAuthenticatedShell() {
    if (authenticatedShellInitialized) {
      return;
    }
    authenticatedShellInitialized = true;
    initTabs();
    initChat();
    initTriage();
    initLogs();
    showTab(tabFromHash(), false);
    checkHealth();
    window.setInterval(checkHealth, HEALTH_INTERVAL_MS);
    const logout = $("staff-logout");
    if (logout) {
      logout.addEventListener("click", handleStaffLogout);
    }
  }

  function init() {
    $("staff-login-form").addEventListener("submit", handleUnifiedLogin);
    verifyStaffSession();
    const params = new URLSearchParams(window.location.search);
    if (params.get("expired") === "1" && !state.staffToken) {
      showError($("staff-login-error"), "Your session has expired. Please sign in again.");
      if (window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", window.location.pathname);
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
