import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, test } from "node:test";
import { JSDOM } from "jsdom";
import { act, createElement } from "react";
import { createServer } from "vite";

const originalFetch = globalThis.fetch;
const dom = new JSDOM('<div id="root"></div>', { url: "http://localhost:5173/" });
const body = dom.window.document.body;
const example = {
  id: 42,
  title: "VPN keeps dropping",
  description: "The VPN disconnects every few minutes.",
  requester_id: "employee-test-id",
  category: "Network",
  priority: "Medium",
  recommended_team: "Network Support",
  status: "Open",
  classification_source: "model",
  created_at: "2026-01-01T11:55:00Z",
  updated_at: "2026-01-01T12:00:00Z",
};
const unassignedConversation = {
  assigned_technician: null, has_requester: true, can_claim: false, can_read: false,
  can_send: false, can_note: false, read_only: false, realtime_topic: null,
};

let server;
let root;
let createRoot;
let EmployeePortal;
let TechnicianDashboard;
let App;
let auth;
let supabase;
let channels;
let apiRequest;
let session;
let onAuthChange;
const employee = { id: "employee-test-id", full_name: "Test Employee", role: "employee" };
const technician = { id: "technician-test-id", full_name: "Test Technician", role: "technician" };

function useSession(profile, token = profile?.id) {
  session = profile ? { user: { id: profile.id, email: "test@example.test" }, access_token: token } : null;
  onAuthChange?.(session ? "SIGNED_IN" : "SIGNED_OUT", session);
}

before(async () => {
  process.env.VITE_SUPABASE_URL = "https://auth.example.test";
  process.env.VITE_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_testing_isolated_fixture";
  process.env.VITE_API_BASE_URL = "http://localhost:8000";
  process.env.VITE_TICKET_REALTIME = "true";
  Object.assign(globalThis, {
    window: dom.window,
    document: dom.window.document,
    FormData: dom.window.FormData,
    IS_REACT_ACT_ENVIRONMENT: true,
  });
  const dialog = dom.window.HTMLDialogElement.prototype;
  dialog.showModal ??= function () { this.open = true; };
  dialog.close ??= function () {
    this.open = false;
    this.dispatchEvent(new window.Event("close"));
  };
  ({ createRoot } = await import("react-dom/client"));
  server = await createServer({ server: { middlewareMode: true, ws: false }, appType: "custom" });
  ({ default: EmployeePortal } = await server.ssrLoadModule("/src/pages/EmployeePortal.jsx"));
  ({ default: TechnicianDashboard } = await server.ssrLoadModule("/src/pages/TechnicianDashboard.jsx"));
  ({ default: App } = await server.ssrLoadModule("/src/App.jsx"));
  const { getSupabase } = await server.ssrLoadModule("/src/services/supabase.js");
  ({ apiRequest } = await server.ssrLoadModule("/src/services/api.js"));
  supabase = getSupabase();
  auth = supabase.auth;
});

beforeEach(() => {
  dom.window.history.replaceState({}, "", "/");
  root = createRoot(document.getElementById("root"));
  auth.getSession = async () => ({ data: { session } });
  auth.refreshSession = async () => ({ data: { session: null } });
  auth.onAuthStateChange = (callback) => {
    onAuthChange = callback;
    queueMicrotask(() => onAuthChange === callback && callback("INITIAL_SESSION", session));
    return { data: { subscription: { unsubscribe: () => { onAuthChange = undefined; } } } };
  };
  auth.signOut = async () => { useSession(null); return {}; };
  auth.signInWithPassword = async () => { throw new Error("Unexpected login request"); };
  auth.signUp = async () => { throw new Error("Unexpected registration request"); };
  auth.resetPasswordForEmail = async () => { throw new Error("Unexpected password reset request"); };
  auth.updateUser = async () => { throw new Error("Unexpected password update"); };
  channels = [];
  supabase.realtime.setAuth = async () => {};
  supabase.channel = (topic, options) => {
    const channel = {
      topic,
      options,
      on(type, filter, handler) {
        assert.equal(type, "broadcast");
        assert.equal(filter.event, "conversation_changed");
        this.broadcast = handler;
        return this;
      },
      subscribe(handler) {
        this.status = handler;
        return this;
      },
    };
    channels.push(channel);
    return channel;
  };
  supabase.removeChannel = async (channel) => { channel.removed = true; };
  useSession(employee);
});

afterEach(async () => {
  await act(async () => { root.unmount(); });
  globalThis.fetch = originalFetch;
});

after(async () => {
  await auth?.dispose();
  await server?.close();
  dom.window.close();
});

function response(data, status = 200) {
  return Response.json(data, { status });
}

async function render(Component) {
  await act(async () => { root.render(createElement(Component)); });
}

async function submit(form) {
  await act(async () => {
    form.dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  });
}

async function click(element) {
  assert.ok(element, "Expected a clickable element");
  await act(async () => {
    element.dispatchEvent(new window.MouseEvent("click", { bubbles: true, cancelable: true, button: 0 }));
  });
}

async function eventually(check) {
  const deadline = Date.now() + 5000;
  do {
    if (check()) return;
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 25)); });
  } while (Date.now() < deadline);
  assert.ok(check(), "Expected the UI to update");
}

test("employee form rejects whitespace and keeps required fields and length limits", async () => {
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push([new URL(url).pathname, options.method]);
    return response([]);
  };
  await render(EmployeePortal);
  const form = body.querySelector("form");
  assert.equal(form.elements.title.required, true);
  assert.equal(form.elements.title.maxLength, 160);
  assert.equal(form.elements.description.maxLength, 5000);
  form.elements.title.value = " ";
  form.elements.description.value = example.description;
  await submit(form);
  assert.match(body.querySelector('[role="alert"]').textContent, /Enter a title/);
  assert.deepEqual(requests, [["/tickets", undefined]]);
});

test("employee submits a ticket and sees its ID and classification in the ticket list", async () => {
  let tickets = [];
  let completeSubmission;
  globalThis.fetch = async (url, options) => {
    const endpoint = new URL(url);
    assert.equal(endpoint.pathname, "/tickets");
    if (options.method === "POST") {
      assert.deepEqual(JSON.parse(options.body), {
        title: example.title, description: example.description, impact: null, urgency: null,
      });
      tickets = [example];
      return new Promise((resolve) => {
        completeSubmission = resolve;
      });
    }
    assert.equal(endpoint.searchParams.has("requester_id"), false);
    assert.equal(options.headers.get("Authorization"), `Bearer ${employee.id}`);
    return response(tickets);
  };
  await render(EmployeePortal);
  const form = body.querySelector("form");
  form.elements.title.value = `  ${example.title}  `;
  form.elements.description.value = example.description;
  await submit(form);
  assert.match(body.querySelector('[role="status"]').textContent, /Submitting ticket/);
  assert.equal(form.querySelector("fieldset").disabled, true);

  await act(() => completeSubmission(response(example, 201)));

  assert.doesNotMatch(body.textContent, /Submitting ticket/);
  assert.equal(form.querySelector("fieldset").disabled, false);
  assert.match(body.textContent, /Ticket #42 was submitted/);
  const ticket = body.querySelector(".ticket-list li");
  for (const value of [example.title, "Open", "Network", "Medium", "Network Support"]) {
    assert.ok(ticket.textContent.includes(value));
  }
  assert.equal(form.elements.title.value, "");
});

test("ticket loading and API errors are visible, with refresh available", async () => {
  let complete;
  globalThis.fetch = () => new Promise((resolve) => { complete = resolve; });
  await render(EmployeePortal);
  assert.match(body.querySelector('[role="status"]').textContent, /Loading tickets/);
  assert.equal(body.querySelector(".section-heading button").disabled, true);
  await act(() => complete(response({ detail: "Ticket storage is unavailable." }, 503)));
  assert.match(body.querySelector('[role="alert"]').textContent, /Ticket storage is unavailable/);
  globalThis.fetch = async () => response([example]);
  await click(body.querySelector(".section-heading button"));
  assert.equal(body.querySelector('[role="alert"]'), null);
  assert.match(body.querySelector(".ticket-list").textContent, /VPN keeps dropping/);
  globalThis.fetch = () => new Promise((resolve) => { complete = resolve; });
  const refreshButton = body.querySelector(".section-heading button");
  await click(refreshButton);

  assert.match(body.querySelector('[role="status"]').textContent, /Refreshing tickets/);
  assert.match(body.querySelector(".ticket-list").textContent, /VPN keeps dropping/);
  assert.equal(refreshButton.disabled, true);

  await act(() => complete(response([])));

  assert.doesNotMatch(body.textContent, /Refreshing tickets/);
  assert.match(body.textContent, /No tickets submitted yet/);
  assert.equal(refreshButton.disabled, false);
});

test("an unsuccessful submission displays the API error and preserves the draft", async () => {
  globalThis.fetch = async (_url, options) => options.method === "POST"
    ? response({ detail: "Ticket storage is unavailable." }, 503)
    : response([]);
  await render(EmployeePortal);
  const form = body.querySelector("form");
  form.elements.title.value = example.title;
  form.elements.description.value = example.description;
  await submit(form);
  assert.match(body.querySelector('[role="alert"]').textContent, /Ticket storage is unavailable/);
  assert.equal(form.elements.title.value, example.title);
  assert.equal(form.elements.description.value, example.description);
  assert.doesNotMatch(body.textContent, /was submitted/);
});

test("employee edits a ticket and sees its updated title and recommended team", async () => {
  let ticket = example;
  let attempt = 0;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/conversation")) return response(unassignedConversation);
    if (options.method === "PUT") {
      assert.equal(new URL(url).pathname, "/tickets/42/details");
      const changes = JSON.parse(options.body);
      assert.deepEqual(changes, { title: "Laptop loses power", description: "The laptop shuts down even when plugged in." });
      attempt += 1;
      if (attempt === 1) return response({ detail: "Ticket storage is unavailable." }, 503);
      ticket = { ...ticket, ...changes, category: "Hardware", recommended_team: "Hardware Support" };
      return response(ticket);
    }
    return response([ticket]);
  };
  await render(EmployeePortal);
  await click(body.querySelector('.ticket-list button[aria-haspopup="dialog"]'));
  const dialog = body.querySelector("dialog[open]");
  assert.ok(dialog);
  for (const text of [example.title, example.description, "Open", "Network Support", "Submitted", "Last updated"]) {
    assert.ok(dialog.textContent.includes(text));
  }
  await click([...dialog.querySelectorAll("button")].find((button) => button.textContent.trim() === "Edit ticket"));
  const form = dialog.querySelector("form");
  assert.equal(document.activeElement, form.elements.title);
  assert.equal(form.elements.description.value, example.description);
  form.elements.title.value = "Laptop loses power";
  form.elements.description.value = "The laptop shuts down even when plugged in.";
  await submit(form);
  assert.match(dialog.querySelector('[role="alert"]').textContent, /storage is unavailable/);
  assert.equal(form.elements.description.value, "The laptop shuts down even when plugged in.");
  await submit(form);
  assert.match(dialog.querySelector('[role="status"]').textContent, /Recommended team is now Hardware Support/);
  assert.match(dialog.querySelector(".ticket-description").textContent, /shuts down even when plugged in/);
  assert.match(body.querySelector(".ticket-list").textContent, /Laptop loses power.*Hardware Support/);
  await click(dialog.querySelector(".section-heading button"));
  assert.equal(body.querySelector("dialog"), null);
});

test("technician filters tickets and saves status, category, and priority overrides", async () => {
  useSession(technician);
  let ticket = example;
  const otherTickets = [
    { ...example, id: 44, title: "Printer jam", category: "Hardware" },
    { ...example, id: 43, title: "Office network down", priority: "High" },
  ];
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/conversation")) return response(unassignedConversation);
    if (options.method === "PATCH") {
      assert.equal(new URL(url).pathname, "/tickets/42");
      assert.deepEqual(JSON.parse(options.body), {
        status: "Resolved", category: "Hardware", priority: "High",
      });
      ticket = {
        ...ticket, status: "Resolved", category: "Hardware", priority: "High",
        recommended_team: "Hardware Support", updated_at: "2026-01-01T12:01:00Z",
      };
      return response(ticket);
    }
    return response([...otherTickets, ticket]);
  };
  await render(TechnicianDashboard);
  const [statusFilter, categoryFilter, priorityFilter] = body.querySelectorAll(".ticket-filters select");
  const filterBy = (filter, value) => act(() => {
    filter.value = value;
    filter.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await filterBy(categoryFilter, "Network");
  assert.equal(body.querySelectorAll(".ticket-list li").length, 2);
  await filterBy(priorityFilter, "Medium");
  assert.equal(body.querySelectorAll(".ticket-list li").length, 1);
  assert.match(body.querySelector(".ticket-list").textContent, /VPN keeps dropping/);
  assert.match(body.textContent, /1 of 3 tickets/);
  await filterBy(statusFilter, "Resolved");
  assert.match(body.textContent, /No matching tickets/);
  await click([...body.querySelectorAll("button")].find((button) => button.textContent.trim() === "Clear filters"));
  assert.equal(body.querySelectorAll(".ticket-list li").length, 3);
  const openTicket = [...body.querySelectorAll(".ticket-link")].find((button) => button.textContent.includes("#42"));
  await click(openTicket);
  assert.match(document.activeElement.textContent, /Ticket #42/);
  assert.match(body.querySelector(".ticket-details").textContent, /The VPN disconnects every few minutes/);
  const form = body.querySelector("form");
  form.elements.status.value = "Resolved";
  form.elements.category.value = "Hardware";
  form.elements.priority.value = "High";
  await submit(form);
  assert.match(body.querySelector(".ticket-list").textContent, /Resolved.*Hardware.*High.*Hardware Support/);
  assert.match(body.textContent, /Ticket #42 was updated/);
  await click(body.querySelector(".ticket-details .section-heading button"));
  assert.equal(document.activeElement, openTicket);
});

test("technicians can filter for flagged tickets and resolving a ticket clears the flag", async () => {
  useSession(technician);
  let flagged = { ...example, id: 44, title: "Company-wide outage", priority: "Critical", needs_priority_review: true };
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/conversation")) return response(unassignedConversation);
    if (options.method === "PATCH") {
      assert.equal(new URL(url).pathname, "/tickets/44");
      assert.deepEqual(JSON.parse(options.body), { status: "Resolved" });
      flagged = { ...flagged, status: "Resolved", needs_priority_review: false };
      return response(flagged);
    }
    return response([flagged, example]);
  };
  await render(TechnicianDashboard);
  assert.equal(body.querySelectorAll(".ticket-list li").length, 2);
  assert.equal(body.querySelectorAll(".ticket-list .priority-review-badge").length, 1);
  const reviewFilter = body.querySelector(".priority-review-filter input");
  await click(reviewFilter);
  assert.equal(reviewFilter.checked, true);
  assert.equal(body.querySelectorAll(".ticket-list li").length, 1);
  assert.match(body.querySelector(".ticket-list").textContent, /Company-wide outage/);
  await click(body.querySelector(".ticket-link"));
  assert.match(body.querySelector(".ticket-details .priority-review-badge").textContent, /Needs priority review/);
  const [, resolve] = body.querySelectorAll(".ticket-status-actions button");
  await click(resolve);
  assert.match(body.textContent, /No matching tickets/);
  assert.equal(body.querySelector(".ticket-details .priority-review-badge"), null);
  await click([...body.querySelectorAll("button")].find((button) => button.textContent.trim() === "Clear filters"));
  assert.equal(reviewFilter.checked, false);
  assert.equal(body.querySelectorAll(".ticket-list li").length, 2);
});

test("quick status updates keep the ticket and routing draft intact on a failed save", async () => {
  useSession(technician);
  let ticket = example;
  let finishUpdate;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/conversation")) return response(unassignedConversation);
    if (options.method !== "PATCH") return response([ticket]);
    assert.equal(new URL(url).pathname, "/tickets/42");
    assert.deepEqual(JSON.parse(options.body), { status: "In Progress" });
    return new Promise((resolve) => { finishUpdate = resolve; });
  };
  await render(TechnicianDashboard);
  const statusFilter = body.querySelector(".ticket-filters select");
  await act(() => {
    statusFilter.value = "Open";
    statusFilter.dispatchEvent(new window.Event("change", { bubbles: true }));
  });
  await click(body.querySelector(".ticket-link"));
  const form = body.querySelector("form");
  form.elements.category.value = "Hardware";
  form.elements.priority.value = "High";
  const [inProgress, resolve] = body.querySelectorAll(".ticket-status-actions button");
  await click(inProgress);
  assert.equal(inProgress.disabled, true);
  assert.equal(resolve.disabled, true);
  assert.equal(form.elements.category.matches(":disabled"), true);
  await act(() => finishUpdate(response({ detail: "Ticket storage is unavailable." }, 503)));
  assert.match(body.querySelector('[role="alert"]').textContent, /Ticket storage is unavailable/);
  assert.match(body.querySelector(".ticket-list").textContent, /Open/);
  assert.equal(inProgress.disabled, false);
  await click(inProgress);
  ticket = { ...ticket, status: "In Progress", updated_at: "2026-01-01T12:01:00Z" };
  await act(() => finishUpdate(response(ticket)));
  assert.equal(body.querySelector('[role="alert"]'), null);
  assert.match(body.textContent, /No matching tickets/);
  assert.match(body.querySelector(".ticket-details .ticket-metadata").textContent, /In Progress.*Network.*Medium/);
  assert.equal(form.elements.status.value, "In Progress");
  assert.equal(form.elements.category.value, "Hardware");
  assert.equal(form.elements.priority.value, "High");
});

test("restores an employee session and denies navigation to the technician route", async () => {
  dom.window.history.replaceState({}, "", "/technician");
  globalThis.fetch = async (url) => response(new URL(url).pathname === "/auth/me" ? employee : []);
  await render(App);
  await eventually(() => body.querySelector("h1")?.textContent === "Employee Portal");
  assert.equal(window.location.pathname, "/");
  assert.equal(body.querySelector('a[href="/technician"]'), null);
});

test("redirects unauthenticated users and displays invalid login credentials", async () => {
  useSession(null);
  globalThis.fetch = () => { throw new Error("Unexpected unauthenticated API call"); };
  auth.signInWithPassword = async () => ({ error: { code: "invalid_credentials" } });
  await render(App);
  await eventually(() => window.location.pathname === "/login");
  const form = body.querySelector("form");
  form.elements.email.value = "test@example.test";
  form.elements.password.value = "wrongpassword";
  await submit(form);
  assert.match(body.querySelector('[role="alert"]').textContent, /Invalid login credentials/);
  assert.equal(form.elements.email.matches(":disabled"), false);
  assert.equal(form.elements.password.matches(":disabled"), false);
});

test("login inputs stay editable during a failed profile check and a retry restores the portal", async () => {
  dom.window.history.replaceState({}, "", "/login");
  let profileRequests = 0;
  let complete;
  globalThis.fetch = (url) => {
    if (new URL(url).pathname !== "/auth/me") return Promise.resolve(response([]));
    profileRequests += 1;
    return new Promise((resolve, reject) => { complete = { resolve, reject }; });
  };
  await render(App);
  const form = body.querySelector("form");
  assert.match(body.querySelector('[role="status"]').textContent, /Checking your session/);
  for (const name of ["email", "password"]) {
    const input = form.elements[name];
    assert.equal(input.matches(":disabled"), false);
    input.focus();
    assert.equal(document.activeElement, input);
  }
  form.elements.email.value = "different@example.test";
  form.elements.password.value = "example-password";
  await act(async () => { complete.reject(new TypeError("Failed to fetch")); });
  assert.match(body.querySelector('[role="alert"]').textContent, /Could not reach the Help Desk API/);
  assert.equal(form.elements.email.matches(":disabled"), false);
  assert.equal(form.elements.email.value, "different@example.test");
  assert.equal(form.elements.password.matches(":disabled"), false);
  const retry = [...body.querySelectorAll("button")].find((button) => button.textContent === "Retry profile check");
  await click(retry);
  assert.equal(profileRequests, 2);
  assert.equal(retry.disabled, true);
  assert.equal(form.elements.password.matches(":disabled"), false);
  await act(async () => { complete.resolve(response(employee)); });
  await eventually(() => body.querySelector("h1")?.textContent === "Employee Portal");
});

test("a rejected restored session refreshes once and leaves the sign-in form usable", async () => {
  let refreshes = 0;
  let requests = 0;
  auth.refreshSession = async () => {
    refreshes += 1;
    useSession(employee, "refreshed-but-rejected");
    return { data: { session } };
  };
  globalThis.fetch = async () => { requests += 1; return response({}, 401); };
  await render(App);
  await eventually(() => window.location.pathname === "/login");
  assert.equal(refreshes, 1);
  assert.equal(requests, 2);
  assert.equal(session, null);
  assert.equal(body.querySelector('[name="email"]').matches(":disabled"), false);
});

test("a profile denial does not prevent a new login attempt", async () => {
  dom.window.history.replaceState({}, "", "/login");
  let authenticatedAgain = false;
  auth.signInWithPassword = async () => {
    authenticatedAgain = true;
    return { data: { session } };
  };
  globalThis.fetch = async (url) => {
    if (new URL(url).pathname !== "/auth/me") return response([]);
    return authenticatedAgain ? response(employee) : response({ detail: "Profile access denied." }, 403);
  };
  await render(App);
  assert.match(body.querySelector('[role="alert"]').textContent, /Profile access denied/);
  const form = body.querySelector("form");
  form.elements.email.value = "employee@example.test";
  form.elements.password.value = "example-password";
  await submit(form);
  await eventually(() => body.querySelector("h1")?.textContent === "Employee Portal");
});

test("registration validates confirmation and sends only full name as metadata", async () => {
  useSession(null);
  dom.window.history.replaceState({}, "", "/register");
  let request;
  auth.signUp = async (payload) => {
    request = payload;
    return { data: { session: null } };
  };
  await render(App);
  const form = body.querySelector("form");
  form.elements.full_name.value = " Test Employee ";
  form.elements.email.value = "test@example.test";
  form.elements.password.value = "example-password";
  form.elements.confirm.value = "mismatch";
  await submit(form);
  assert.match(body.querySelector('[role="alert"]').textContent, /confirm the same password/);
  assert.equal(request, undefined);
  form.elements.confirm.value = "example-password";
  await submit(form);
  assert.deepEqual(request.options.data, { full_name: "Test Employee" });
  assert.equal(request.options.emailRedirectTo, "http://localhost:5173/login");
  assert.match(body.textContent, /Check your email/);
});

test("requests password recovery and updates the password from an authenticated recovery session", async () => {
  useSession(null);
  dom.window.history.replaceState({}, "", "/forgot-password");
  auth.resetPasswordForEmail = async (email, options) => {
    assert.equal(email, "test@example.test");
    assert.equal(options.redirectTo, "http://localhost:5173/reset-password");
    return {};
  };
  await render(App);
  const form = body.querySelector("form");
  form.elements.email.value = "test@example.test";
  await submit(form);
  assert.match(body.textContent, /password reset link/);
  auth.updateUser = async ({ password }) => {
    assert.equal(password, "new-example-password");
    return {};
  };
  globalThis.fetch = async () => response(employee);
  await act(async () => {
    useSession(employee);
    root.unmount();
  });
  dom.window.history.replaceState({}, "", "/reset-password");
  root = createRoot(document.getElementById("root"));
  await render(App);
  const resetForm = body.querySelector("form");
  resetForm.elements.password.value = "new-example-password";
  resetForm.elements.confirm.value = "new-example-password";
  await submit(resetForm);
  assert.match(body.textContent, /Password updated/);
});

test("ticket participants exchange replies and technicians write notes, resolve, and reopen", async () => {
  useSession(null);
  let ticket;
  let assigned = false;
  let failedRequest;
  const messages = [];
  auth.signInWithPassword = async ({ email }) => {
    useSession(email.startsWith("tech") ? technician : employee);
    return { data: { session } };
  };
  globalThis.fetch = async (url, options) => {
    const parsed = new URL(url);
    const path = parsed.pathname;
    const actor = options.headers.get("Authorization") === `Bearer ${technician.id}` ? technician : employee;
    if (path === "/auth/me") return response(actor);
    if (path === "/tickets/42/assignment") {
      assert.equal(actor, technician);
      assert.equal(options.method, "PUT");
      assigned = true;
    }
    if (path === "/tickets/42/messages") {
      const visible = messages.filter((message) => actor === technician || !message.is_internal)
        .map((message) => ({ ...message, sent_by_you: message.sender_role === actor.role }));
      if (options.method !== "POST") {
        const after = parsed.searchParams.get("after");
        const start = after ? visible.findIndex((message) => message.id === after) + 1 : 0;
        return response({ messages: visible.slice(start), has_more: false });
      }
      assert.equal(assigned, true);
      const { request_id, message, is_internal } = JSON.parse(options.body);
      assert.match(request_id, /^[\da-f-]{36}$/);
      if (actor === employee && !failedRequest) {
        failedRequest = request_id;
        return response({ detail: "Could not save this message." }, 503);
      }
      if (actor === employee) assert.equal(request_id, failedRequest);
      const saved = {
        id: crypto.randomUUID(), message, is_internal, sender_role: actor.role, sender_name: actor.full_name,
        created_at: `2026-01-01T12:00:0${messages.length}.000000Z`, sent_by_you: true,
      };
      messages.push(saved);
      return response(saved, 201);
    }
    if (["/tickets/42/assignment", "/tickets/42/conversation"].includes(path)) {
      const resolved = ticket.status === "Resolved";
      return response({
        ...unassignedConversation,
        assigned_technician: assigned ? technician.full_name : null,
        can_claim: !assigned && actor === technician,
        can_read: assigned || actor === employee,
        can_send: assigned && !resolved,
        can_note: assigned && !resolved && actor === technician,
        read_only: resolved,
        realtime_topic: assigned ? `helpdesk:ticket:42:${actor.id}` : null,
      });
    }
    if (options.method === "POST") {
      assert.equal(actor, employee);
      ticket = example;
      return response(ticket, 201);
    }
    if (options.method === "PATCH") {
      assert.equal(actor, technician);
      const changes = JSON.parse(options.body);
      const nextStatus = { Open: "In Progress", "In Progress": "Resolved", Resolved: "Open" }[ticket.status];
      assert.deepEqual(changes, { status: nextStatus });
      ticket = { ...ticket, ...changes, updated_at: new Date().toISOString() };
      return response(ticket);
    }
    return response(ticket ? [ticket] : []);
  };
  async function login(email, heading) {
    await eventually(() => window.location.pathname === "/login");
    const form = body.querySelector("form");
    form.elements.email.value = email;
    form.elements.password.value = "example-password";
    await submit(form);
    await eventually(() => body.querySelector("h1")?.textContent === heading);
  }
  await render(App);
  await login("employee@example.test", "Employee Portal");
  const ticketForm = body.querySelector("form");
  ticketForm.elements.title.value = example.title;
  ticketForm.elements.description.value = example.description;
  await submit(ticketForm);
  assert.match(body.textContent, /Ticket #42 was submitted/);
  await click(body.querySelector(".ticket-list button"));
  assert.match(body.querySelector(".ticket-conversation").textContent, /Awaiting technician assignment/);
  assert.equal(body.querySelector(".ticket-conversation form"), null);
  await click(body.querySelector("dialog .section-heading button"));
  await click(body.querySelector("nav button"));
  await login("tech@example.test", "Technician Dashboard");
  assert.equal(window.location.pathname, "/technician");
  await click(body.querySelector(".ticket-link"));
  const claim = body.querySelector(".ticket-conversation button");
  assert.match(claim.textContent, /Assign to me/);
  await click(claim);
  assert.match(body.querySelector(".ticket-conversation").textContent, /Assigned technician: Test Technician/);
  const technicianChat = body.querySelector(".ticket-conversation form");
  technicianChat.elements.message.value = "Does the VPN drop when you switch rooms?";
  await submit(technicianChat);
  assert.equal(technicianChat.elements.message.value, "");
  assert.match(body.querySelector(".own-message").textContent, /switch rooms/);
  technicianChat.elements.visibility.value = "internal";
  technicianChat.elements.message.value = "Check the access point logs.";
  await submit(technicianChat);
  assert.match(body.querySelector(".internal-note").textContent, /Internal note.*access point logs/);
  const [inProgress] = body.querySelectorAll(".ticket-status-actions button");
  await click(inProgress);
  assert.match(body.textContent, /Ticket #42 was updated to In Progress/);
  await click(body.querySelector("nav button"));
  await login("employee@example.test", "Employee Portal");
  assert.match(body.querySelector(".ticket-list").textContent, /In Progress/);
  await click(body.querySelector(".ticket-list button"));
  const dialog = body.querySelector("dialog[open]");
  assert.match(dialog.querySelector(".conversation-messages").textContent, /Test Technician.*switch rooms/);
  assert.doesNotMatch(dialog.textContent, /access point logs/);
  const employeeChat = dialog.querySelector(".ticket-conversation form");
  assert.equal(employeeChat.elements.visibility, undefined);
  employeeChat.elements.message.value = "Yes, it dropped when I moved to the conference room.";
  await submit(employeeChat);
  assert.match(dialog.querySelector('[role="alert"]').textContent, /Could not save this message/);
  assert.match(employeeChat.elements.message.value, /conference room/);
  await submit(employeeChat);
  assert.match(dialog.querySelector(".own-message").textContent, /moved to the conference room/);
  await click(dialog.querySelector(".section-heading button"));
  await click(body.querySelector("nav button"));
  await login("tech@example.test", "Technician Dashboard");
  await click(body.querySelector(".ticket-link"));
  assert.match(body.querySelector(".conversation-messages").textContent, /Test Employee.*conference room/);
  const [, resolve] = body.querySelectorAll(".ticket-status-actions button");
  await click(resolve);
  assert.match(body.textContent, /Ticket #42 was updated to Resolved/);
  assert.equal(body.querySelector(".ticket-conversation textarea").matches(":disabled"), true);
  assert.match(resolve.textContent, /Reopen ticket/);
  await click(resolve);
  assert.match(body.textContent, /Ticket #42 was updated to Open/);
  assert.equal(body.querySelector(".ticket-conversation textarea").matches(":disabled"), false);
});

test("private Realtime signals reconcile missed pages in order and remove the subscription on close", async () => {
  let finishLoading;
  let resolved = false;
  const topic = `helpdesk:ticket:42:${employee.id}`;
  const makeMessage = (index) => ({
    id: `message-${index}`, message: `Reply ${index}`, is_internal: false, sent_by_you: false,
    sender_role: "technician", sender_name: "Test Technician", created_at: `2026-01-01T12:00:0${index}.000000Z`,
  });
  const messages = [makeMessage(1), makeMessage(2)];
  const requested = [];
  const summary = () => ({
    ...unassignedConversation, can_read: true, can_send: !resolved, read_only: resolved,
    assigned_technician: "Test Technician", realtime_topic: topic,
  });
  globalThis.fetch = async (url) => {
    const endpoint = new URL(url);
    if (endpoint.pathname.endsWith("/conversation")) {
      if (!finishLoading) return new Promise((resolve) => { finishLoading = () => resolve(response(summary())); });
      return response(summary());
    }
    if (endpoint.pathname.endsWith("/messages")) {
      requested.push(endpoint.search);
      const after = endpoint.searchParams.get("after");
      const before = endpoint.searchParams.get("before");
      if (before) return response({ messages: messages.slice(0, 1), has_more: false });
      if (!after) return response({ messages: messages.slice(-1), has_more: true });
      const newer = messages.slice(messages.findIndex(({ id }) => id === after) + 1);
      return response({ messages: newer.slice(0, 1), has_more: newer.length > 1 });
    }
    return response([example]);
  };
  await render(EmployeePortal);
  await click(body.querySelector(".ticket-list button"));
  const dialog = body.querySelector("dialog[open]");
  assert.match(dialog.textContent, /Loading conversation/);
  await act(() => finishLoading());
  assert.equal(channels.length, 1);
  const channel = channels[0];
  assert.equal(channel.topic, topic);
  assert.equal(channel.options.config.private, true);
  await act(() => channel.status("SUBSCRIBED"));
  assert.match(dialog.textContent, /Live updates/);
  await click(dialog.querySelector(".ticket-conversation button.secondary-button"));
  assert.deepEqual([...dialog.querySelectorAll(".conversation-messages p")].map((entry) => entry.textContent), ["Reply 1", "Reply 2"]);

  await act(() => channel.status("CHANNEL_ERROR"));
  assert.doesNotMatch(dialog.textContent, /Live updates/);
  messages.push(makeMessage(3), makeMessage(4));
  await act(() => channel.status("SUBSCRIBED"));
  await act(() => { channel.broadcast(); channel.broadcast(); });
  assert.deepEqual([...dialog.querySelectorAll(".conversation-messages p")].map((entry) => entry.textContent),
    ["Reply 1", "Reply 2", "Reply 3", "Reply 4"]);
  assert.ok(requested.includes("?after=message-3"));
  assert.equal(channels.length, 1);

  resolved = true;
  await act(() => channel.broadcast());
  assert.match(dialog.textContent, /read-only until a technician reopens/);
  assert.equal(dialog.querySelector(".ticket-conversation textarea").matches(":disabled"), true);
  await click(dialog.querySelector(".section-heading button"));
  assert.equal(channel.removed, true);
});

test("API refreshes an expired token and preserves the session on a 403", async () => {
  auth.refreshSession = async () => {
    useSession(employee, "refreshed-token");
    return { data: { session } };
  };
  globalThis.fetch = async (_url, options) => (
    options.headers.get("Authorization") === "Bearer refreshed-token"
      ? response([], 200)
      : response({}, 401)
  );
  assert.deepEqual(await apiRequest("/tickets"), []);
  globalThis.fetch = async () => response({ detail: "Technician access is required." }, 403);
  await assert.rejects(apiRequest("/tickets/42"), /Technician access is required/);
  assert.equal(session.access_token, "refreshed-token");
});

test("API clears the session when a refreshed token is also rejected", async () => {
  auth.refreshSession = async () => {
    useSession(employee, "also-invalid");
    return { data: { session } };
  };
  globalThis.fetch = async () => response({}, 401);
  await assert.rejects(apiRequest("/tickets"), /session expired/);
  assert.equal(session, null);
});

test("API distinguishes network failures and server errors without exposing internal details", async () => {
  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  await assert.rejects(apiRequest("/auth/me"), /Could not reach the Help Desk API/);
  globalThis.fetch = async () => response({ detail: "internal database stack trace" }, 500);
  await assert.rejects(
    apiRequest("/auth/me"),
    (error) => /server error/.test(error.message) && !error.message.includes("stack trace"),
  );
  auth.getSession = async () => ({
    data: { session: null }, error: { name: "AuthRetryableFetchError" },
  });
  await assert.rejects(apiRequest("/auth/me"), /Could not reach Supabase Auth/);
});

