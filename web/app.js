(function () {
  "use strict";

  const API = {
    login: "/api/login",
    logout: "/api/logout",
    chat: "/api/chat",
    tickets: "/api/tickets",
  };

  const TALK_TO_PERSON_MESSAGE = "I want to talk to a person";
  const NO_REPLY_TEXT = "No reply yet.";
  const GENERIC_ERROR = "Something went wrong. Please try again.";
  const NETWORK_ERROR = "Unable to reach QuickBasket right now. Please check your connection and try again.";
  const LOGIN_REQUIRED_ERROR = "Please enter your customer ID and the last 4 digits of your phone.";
  const EMPTY_REPLY_FALLBACK = "I could not prepare a reply. Please try again.";
  const TICKETS_ERROR = "We could not load your tickets right now. Please try again.";
  const SESSION_EXPIRED_MESSAGE = "Your session has expired. Please log in again.";

  const state = {
    token: "",
    customerId: "",
    name: "",
    chatId: "",
    messages: [],
    busy: false,
    view: "chat",
    ticketsLoading: false,
    loginBusy: false,
    fromUnifiedLogin: false,
  };

  const dom = {};

  function cacheDom() {
    dom.loginView = document.getElementById("login-view");
    dom.loginForm = document.getElementById("login-form");
    dom.customerIdInput = document.getElementById("customer-id");
    dom.last4Input = document.getElementById("last4");
    dom.loginSubmit = document.getElementById("login-submit");
    dom.loginError = document.getElementById("login-error");
    dom.demoAccount = document.getElementById("demo-account");
    dom.demoApply = document.getElementById("demo-apply");

    dom.appView = document.getElementById("app-view");
    dom.customerName = document.getElementById("customer-name");
    dom.myTicketsBtn = document.getElementById("my-tickets-btn");
    dom.newChatBtn = document.getElementById("new-chat-btn");
    dom.logoutBtn = document.getElementById("logout-btn");

    dom.chatView = document.getElementById("chat-view");
    dom.chatMessages = document.getElementById("chat-messages");
    dom.chatForm = document.getElementById("chat-form");
    dom.chatInput = document.getElementById("chat-input");
    dom.chatSend = document.getElementById("chat-send");
    dom.typingIndicator = document.getElementById("typing-indicator");
    dom.chatError = document.getElementById("chat-error");
    dom.talkToPersonBtn = document.getElementById("talk-to-person-btn");

    dom.ticketsView = document.getElementById("tickets-view");
    dom.ticketsList = document.getElementById("tickets-list");
    dom.ticketsEmpty = document.getElementById("tickets-empty");
    dom.ticketsError = document.getElementById("tickets-error");
    dom.backToChatBtn = document.getElementById("back-to-chat-btn");
    dom.refreshTicketsBtn = document.getElementById("refresh-tickets-btn");
  }

  function el(tagName, className, text) {
    const node = document.createElement(tagName);
    if (className) {
      node.className = className;
    }
    if (typeof text !== "undefined" && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function setHidden(node, hidden) {
    if (node) {
      node.hidden = Boolean(hidden);
    }
  }

  function showError(node, message) {
    if (!node) {
      return;
    }
    if (message) {
      node.textContent = String(message);
      node.hidden = false;
    } else {
      node.textContent = "";
      node.hidden = true;
    }
  }

  function hideError(node) {
    showError(node, "");
  }

  function makeChatId() {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return "chat-" + crypto.randomUUID();
    }
    return "chat-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  function extractErrorMessage(data, status) {
    if (data && typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (status === 401) {
      return "Your session is invalid or has expired. Please log in again.";
    }
    if (status === 429) {
      return "You have sent too many messages. Please wait a few minutes and try again.";
    }
    if (status === 400 || status === 422) {
      return "Please check your message and try again.";
    }
    return GENERIC_ERROR;
  }

  async function apiRequest(path, options) {
    const settings = options || {};
    const method = settings.method || "GET";
    const headers = { Accept: "application/json" };
    if (typeof settings.body !== "undefined") {
      headers["Content-Type"] = "application/json";
    }
    if (settings.auth && state.token) {
      headers.Authorization = "Bearer " + state.token;
    }

    let response;
    try {
      response = await fetch(path, {
        method: method,
        headers: headers,
        body: typeof settings.body === "undefined" ? undefined : JSON.stringify(settings.body),
      });
    } catch (networkFailure) {
      const networkError = new Error(NETWORK_ERROR);
      networkError.status = 0;
      throw networkError;
    }

    let data = null;
    try {
      data = await response.json();
    } catch (parseFailure) {
      data = null;
    }

    if (!response.ok) {
      const requestError = new Error(extractErrorMessage(data, response.status));
      requestError.status = response.status;
      throw requestError;
    }
    return data === null ? {} : data;
  }

  function setLoginBusy(busy) {
    state.loginBusy = Boolean(busy);
    if (dom.loginSubmit) {
      dom.loginSubmit.disabled = state.loginBusy;
      dom.loginSubmit.textContent = state.loginBusy ? "Logging in…" : "Log in";
    }
  }

  function setChatBusy(busy) {
    state.busy = Boolean(busy);
    if (dom.chatSend) {
      dom.chatSend.disabled = state.busy;
    }
    if (dom.chatInput) {
      dom.chatInput.disabled = state.busy;
    }
    if (dom.talkToPersonBtn) {
      dom.talkToPersonBtn.disabled = state.busy;
    }
    if (dom.newChatBtn) {
      dom.newChatBtn.disabled = state.busy;
    }
    if (dom.myTicketsBtn) {
      dom.myTicketsBtn.disabled = state.busy;
    }
    setHidden(dom.typingIndicator, !state.busy);
  }

  function resetSessionState() {
    state.token = "";
    state.customerId = "";
    state.name = "";
    state.chatId = "";
    state.messages = [];
    state.busy = false;
    state.view = "chat";
    state.ticketsLoading = false;
    state.fromUnifiedLogin = false;
  }

  function clearChatMessages() {
    if (dom.chatMessages) {
      dom.chatMessages.replaceChildren();
    }
  }

  function showLogin(message) {
    resetSessionState();
    setLoginBusy(false);
    setChatBusy(false);
    hideError(dom.loginError);
    hideError(dom.chatError);
    hideError(dom.ticketsError);
    setHidden(dom.ticketsEmpty, true);
    if (dom.ticketsList) {
      dom.ticketsList.replaceChildren();
    }
    clearChatMessages();
    if (dom.chatInput) {
      dom.chatInput.value = "";
    }
    if (dom.loginForm) {
      dom.loginForm.reset();
    }
    if (dom.customerName) {
      dom.customerName.textContent = "";
    }
    if (dom.loginView) {
      dom.loginView.hidden = false;
    }
    if (dom.appView) {
      dom.appView.hidden = true;
    }
    if (dom.chatView) {
      dom.chatView.hidden = false;
    }
    if (dom.ticketsView) {
      dom.ticketsView.hidden = true;
    }
    if (message) {
      showError(dom.loginError, message);
    }
    if (dom.customerIdInput) {
      dom.customerIdInput.focus();
    }
  }

  function readHandoffSession() {
    const raw = window.location.hash || "";
    if (raw.indexOf("#session=") !== 0) {
      return null;
    }
    try {
      const parsed = JSON.parse(decodeURIComponent(raw.slice("#session=".length)));
      if (!parsed || typeof parsed.token !== "string" || !parsed.token) {
        return null;
      }
      return parsed;
    } catch (error) {
      return null;
    }
  }

  function clearHandoffHash() {
    if (window.history && typeof window.history.replaceState === "function") {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }

  function startSession(data) {
    state.token = typeof data.token === "string" ? data.token : "";
    state.customerId = typeof data.customer_id === "string" ? data.customer_id : "";
    state.name = typeof data.name === "string" ? data.name : "";
    state.chatId = makeChatId();
    state.messages = [];
    state.busy = false;
    state.view = "chat";
    state.ticketsLoading = false;

    clearChatMessages();
    hideError(dom.loginError);
    hideError(dom.chatError);
    hideError(dom.ticketsError);
    setHidden(dom.ticketsEmpty, true);
    if (dom.ticketsList) {
      dom.ticketsList.replaceChildren();
    }
    if (dom.chatInput) {
      dom.chatInput.value = "";
    }
    if (dom.customerName) {
      dom.customerName.textContent = state.name.trim() || "Customer";
    }
    if (dom.loginView) {
      dom.loginView.hidden = true;
    }
    if (dom.appView) {
      dom.appView.hidden = false;
    }
    if (dom.chatView) {
      dom.chatView.hidden = false;
    }
    if (dom.ticketsView) {
      dom.ticketsView.hidden = true;
    }
    setChatBusy(false);
    setLoginBusy(false);
    if (dom.chatInput) {
      dom.chatInput.focus();
    }
  }

  function handleAuthExpiry() {
    if (state.fromUnifiedLogin) {
      window.location.href = "/?expired=1";
      return;
    }
    showLogin(SESSION_EXPIRED_MESSAGE);
  }

  async function handleLoginSubmit(event) {
    event.preventDefault();
    if (state.loginBusy) {
      return;
    }
    const customerId = dom.customerIdInput.value.trim().toUpperCase();
    const last4 = dom.last4Input.value.trim();
    dom.customerIdInput.value = customerId;
    if (!customerId || !last4) {
      showError(dom.loginError, LOGIN_REQUIRED_ERROR);
      return;
    }
    if (!/^C-\d{3}$/i.test(customerId) || !/^\d{4}$/.test(last4)) {
      showError(dom.loginError, "Use a customer ID such as C-101 and exactly 4 digits.");
      return;
    }
    hideError(dom.loginError);
    setLoginBusy(true);
    try {
      const data = await apiRequest(API.login, {
        method: "POST",
        body: { customer_id: customerId, last4: last4 },
      });
      if (!data || typeof data.token !== "string" || !data.token) {
        throw new Error(GENERIC_ERROR);
      }
      startSession(data);
    } catch (error) {
      showError(dom.loginError, (error && error.message) || GENERIC_ERROR);
    } finally {
      setLoginBusy(false);
    }
  }

  function applyDemoAccount() {
    if (!dom.demoAccount || !dom.customerIdInput || !dom.last4Input) {
      return;
    }
    const credentials = dom.demoAccount.value.split("|");
    if (credentials.length !== 2) {
      return;
    }
    dom.customerIdInput.value = credentials[0];
    dom.last4Input.value = credentials[1];
    hideError(dom.loginError);
    dom.loginForm.requestSubmit();
  }

  function appendMessage(role, text, sources, ticket) {
    const wrapper = el("article", "message message-" + role);
    wrapper.appendChild(el("div", "message-label", role === "user" ? "You" : "Assistant"));
    wrapper.appendChild(el("div", "message-bubble", text));

    if (role === "assistant" && Array.isArray(sources) && sources.length > 0) {
      const sourceBox = el("div", "sources");
      sourceBox.appendChild(el("span", "sources-label", "Sources"));
      const list = el("ul", "source-list");
      sources.forEach(function (source) {
        list.appendChild(el("li", "source-item", source));
      });
      sourceBox.appendChild(list);
      wrapper.appendChild(sourceBox);
    }

    if (role === "assistant" && ticket) {
      const ticketLine = el("div", "ticket-chip");
      ticketLine.appendChild(el("span", "ticket-label", "Ticket " + ticket.ticket_id));
      ticketLine.appendChild(el("span", "ticket-status", "Status: " + ticket.status));
      wrapper.appendChild(ticketLine);
    }

    dom.chatMessages.appendChild(wrapper);
    dom.chatMessages.scrollTop = dom.chatMessages.scrollHeight;
  }

  function normalizeSources(value) {
    if (!Array.isArray(value)) {
      return [];
    }
    const output = [];
    value.forEach(function (item) {
      if (typeof item === "string" && item.trim()) {
        output.push(item);
      } else if (item !== null && typeof item !== "undefined") {
        output.push(String(item));
      }
    });
    return output;
  }

  function normalizeTicket(value) {
    if (!value || typeof value !== "object") {
      return null;
    }
    const ticketId = typeof value.ticket_id === "string" ? value.ticket_id.trim() : "";
    if (!ticketId) {
      return null;
    }
    const status = typeof value.status === "string" && value.status.trim() ? value.status.trim() : "open";
    return { ticket_id: ticketId, status: status };
  }

  async function sendMessage(rawText, clearComposer) {
    const message = String(typeof rawText === "undefined" || rawText === null ? "" : rawText).trim();
    if (!message || state.busy || !state.token) {
      return;
    }
    const requestToken = state.token;
    if (clearComposer) {
      dom.chatInput.value = "";
    }
    state.messages.push({ role: "user", text: message, sources: [], ticket: null });
    appendMessage("user", message, [], null);
    hideError(dom.chatError);
    setChatBusy(true);

    try {
      const data = await apiRequest(API.chat, {
        method: "POST",
        auth: true,
        body: { chat_id: state.chatId, message: message },
      });
      if (state.token !== requestToken) {
        return;
      }
      const reply = data && typeof data.reply === "string" && data.reply.trim()
        ? data.reply
        : EMPTY_REPLY_FALLBACK;
      const sources = normalizeSources(data && data.sources);
      const ticket = normalizeTicket(data && data.ticket);
      state.messages.push({ role: "assistant", text: reply, sources: sources, ticket: ticket });
      appendMessage("assistant", reply, sources, ticket);
    } catch (error) {
      if (error && error.status === 401) {
        handleAuthExpiry();
        return;
      }
      showError(dom.chatError, (error && error.message) || GENERIC_ERROR);
    } finally {
      if (state.token === requestToken) {
        setChatBusy(false);
        if (dom.chatInput) {
          dom.chatInput.focus();
        }
      } else {
        setHidden(dom.typingIndicator, true);
      }
    }
  }

  function handleChatSubmit(event) {
    event.preventDefault();
    sendMessage(dom.chatInput.value, true);
  }

  function handleTalkToPerson() {
    if (!state.token || state.busy) {
      return;
    }
    showChatView();
    sendMessage(TALK_TO_PERSON_MESSAGE, false);
  }

  function showChatView() {
    state.view = "chat";
    setHidden(dom.chatView, false);
    setHidden(dom.ticketsView, true);
  }

  function showTicketsView() {
    state.view = "tickets";
    setHidden(dom.chatView, true);
    setHidden(dom.ticketsView, false);
  }

  function handleNewChat() {
    if (!state.token || state.busy) {
      return;
    }
    state.chatId = makeChatId();
    state.messages = [];
    clearChatMessages();
    hideError(dom.chatError);
    setHidden(dom.typingIndicator, true);
    if (dom.chatInput) {
      dom.chatInput.value = "";
    }
    showChatView();
    if (dom.chatInput && !dom.chatInput.disabled) {
      dom.chatInput.focus();
    }
  }

  function buildTicketCard(ticket) {
    const card = el("li", "ticket-card");

    const head = el("div", "ticket-head");
    const ticketId = String(ticket.ticket_id || "Ticket");
    head.appendChild(el("span", "ticket-id", "Ticket " + ticketId));
    const rawStatus = String(ticket.status || "unknown");
    const statusClass = rawStatus.toLowerCase().replace(/[^a-z0-9_-]+/g, "-");
    head.appendChild(el("span", "badge status-" + statusClass, rawStatus));
    card.appendChild(head);

    const summary = typeof ticket.summary === "string" ? ticket.summary.trim() : "";
    card.appendChild(el("p", "ticket-summary", summary || "No summary available."));

    const hasOrder = typeof ticket.order_id !== "undefined"
      && ticket.order_id !== null
      && String(ticket.order_id).trim() !== "";
    if (hasOrder) {
      card.appendChild(el("p", "ticket-order", "Order: " + String(ticket.order_id).trim()));
    }

    const replyBox = el("div", "ticket-reply");
    replyBox.appendChild(el("span", "field-label", "Staff reply"));
    const staffReply = typeof ticket.staff_reply === "string" ? ticket.staff_reply.trim() : "";
    replyBox.appendChild(el("p", "staff-reply", staffReply || NO_REPLY_TEXT));
    card.appendChild(replyBox);

    return card;
  }

  function renderTickets(tickets) {
    dom.ticketsList.replaceChildren();
    hideError(dom.ticketsError);
    if (!Array.isArray(tickets) || tickets.length === 0) {
      setHidden(dom.ticketsEmpty, false);
      return;
    }
    setHidden(dom.ticketsEmpty, true);
    tickets.forEach(function (ticket) {
      if (ticket && typeof ticket === "object") {
        dom.ticketsList.appendChild(buildTicketCard(ticket));
      }
    });
    if (dom.ticketsList.children.length === 0) {
      setHidden(dom.ticketsEmpty, false);
    }
  }

  async function loadTickets() {
    if (!state.token || state.ticketsLoading) {
      return;
    }
    const requestToken = state.token;
    state.ticketsLoading = true;
    hideError(dom.ticketsError);
    setHidden(dom.ticketsEmpty, true);
    dom.ticketsList.replaceChildren();
    if (dom.refreshTicketsBtn) {
      dom.refreshTicketsBtn.disabled = true;
    }
    if (dom.myTicketsBtn) {
      dom.myTicketsBtn.disabled = true;
    }

    try {
      const data = await apiRequest(API.tickets, { method: "GET", auth: true });
      if (state.token !== requestToken) {
        return;
      }
      if (!data || !Array.isArray(data.tickets)) {
        throw new Error(TICKETS_ERROR);
      }
      renderTickets(data.tickets);
    } catch (error) {
      if (error && error.status === 401) {
        handleAuthExpiry();
        return;
      }
      showError(dom.ticketsError, (error && error.message) || TICKETS_ERROR);
    } finally {
      state.ticketsLoading = false;
      if (state.token === requestToken) {
        if (dom.refreshTicketsBtn) {
          dom.refreshTicketsBtn.disabled = false;
        }
        if (dom.myTicketsBtn) {
          dom.myTicketsBtn.disabled = Boolean(state.busy);
        }
      }
    }
  }

  function handleMyTickets() {
    if (!state.token || state.busy) {
      return;
    }
    showTicketsView();
    loadTickets();
  }

  function handleRefreshTickets() {
    if (!state.token || state.view !== "tickets" || state.ticketsLoading) {
      return;
    }
    loadTickets();
  }

  function handleBackToChat() {
    if (!state.token) {
      return;
    }
    showChatView();
    if (dom.chatInput && !state.busy) {
      dom.chatInput.focus();
    }
  }

  async function handleLogout() {
    const requestToken = state.token;
    if (!requestToken) {
      showLogin("");
      return;
    }
    if (dom.logoutBtn) {
      dom.logoutBtn.disabled = true;
    }
    try {
      await apiRequest(API.logout, { method: "POST", auth: true });
    } catch (error) {
      // Local state is cleared even if the token expired or the network is unavailable.
    } finally {
      if (dom.logoutBtn) {
        dom.logoutBtn.disabled = false;
      }
      if (state.token === requestToken) {
        const returnToUnified = state.fromUnifiedLogin;
        showLogin("");
        if (returnToUnified) {
          window.location.href = "/";
        }
      }
    }
  }

  function bindEvents() {
    dom.loginForm.addEventListener("submit", handleLoginSubmit);
    if (dom.demoApply) {
      dom.demoApply.addEventListener("click", applyDemoAccount);
    }
    dom.chatForm.addEventListener("submit", handleChatSubmit);
    dom.talkToPersonBtn.addEventListener("click", handleTalkToPerson);
    dom.newChatBtn.addEventListener("click", handleNewChat);
    dom.myTicketsBtn.addEventListener("click", handleMyTickets);
    dom.backToChatBtn.addEventListener("click", handleBackToChat);
    dom.refreshTicketsBtn.addEventListener("click", handleRefreshTickets);
    dom.logoutBtn.addEventListener("click", handleLogout);
  }

  function init() {
    cacheDom();
    bindEvents();
    const handoff = readHandoffSession();
    if (handoff) {
      clearHandoffHash();
      state.fromUnifiedLogin = true;
      startSession(handoff);
      return;
    }
    showLogin("");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
