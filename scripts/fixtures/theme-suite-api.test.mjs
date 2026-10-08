import assert from "node:assert/strict";
import test from "node:test";
import { fixtureFor } from "./theme-suite-api.mjs";

function assertDates(value, path = "response") {
  if (Array.isArray(value)) return value.forEach((item, index) => assertDates(item, `${path}[${index}]`));
  if (!value || typeof value !== "object") return;
  for (const [key, item] of Object.entries(value)) {
    if (item !== null && /_(at|until|from)$/.test(key)) {
      assert.equal(typeof item, "string", `${path}.${key} must be a timestamp`);
      assert.match(item, /^\d{4}-\d{2}-\d{2}T/, `${path}.${key} must have a zero-padded ISO date`);
      assert.ok(Number.isFinite(Date.parse(item)), `${path}.${key} must parse in the browser`);
    }
    assertDates(item, `${path}.${key}`);
  }
}

test("all dated example sessions remain visible and session-message dates are valid", () => {
  const sessions = fixtureFor("/api/sessions", "GET");
  assert.equal(sessions.length, 3);
  assert.equal(sessions.filter((session) => new Date(session.created_at).getTime() > 0).length, 3);
  assertDates(sessions);
  for (const session of sessions) {
    const messages = fixtureFor(`/api/sessions/${session.session_id}/messages`, "GET");
    assert.equal(messages.length, 2);
    assertDates(messages);
  }
});

test("knowledge fixtures retain counts and valid timestamps", () => {
  const spaces = fixtureFor("/api/admin/kb", "GET");
  assert.equal(spaces.length, 5);
  assertDates(spaces);
  assertDates(fixtureFor("/api/knowledge-bases/accessible", "GET"));
  for (const space of spaces) {
    const catalog = fixtureFor(`/api/admin/knowledge-base-operations/kb/${space.kb_id}/documents`, "GET");
    assert.equal(catalog.documents.length, catalog.document_count);
    assertDates(catalog);
  }
});

test("person directory has four anonymous records with real response and action shapes", () => {
  const response = fixtureFor("/api/admin/users", "GET");
  assert.equal(response.items.length, 4);
  assert.equal(response.total, 4);
  assert.deepEqual(response.status_counts, { active: 2, disabled: 1, archived: 1 });
  assertDates(response);
  for (const person of response.items) {
    assert.ok(person.display_name.startsWith("示例用户 "));
    assert.match(person.email, /@example\.invalid$/);
    for (const action of ["edit", "reset_password", "deactivate", "reactivate", "archive", "restore", "purge"]) {
      assert.equal(typeof person.actions[action].allowed, "boolean");
    }
  }
  const departments = fixtureFor("/api/admin/departments", "GET");
  assert.equal(departments.length, 2);
  assert.ok(response.items.every((person) => departments.some((department) => department.department_id === person.primary_department_id)));
});

test("person directory honors status, search and pagination without changing global status totals", () => {
  assert.equal(fixtureFor("/api/admin/users?status=ACTIVE", "GET").total, 2);
  assert.equal(fixtureFor("/api/admin/users?status=DISABLED", "GET").items[0].status, "DISABLED");
  assert.equal(fixtureFor("/api/admin/users?status=ARCHIVED", "GET").items[0].status, "ARCHIVED");
  assert.equal(fixtureFor("/api/admin/users?q=example_user_2", "GET").items[0].username, "example_user_2");
  assert.equal(fixtureFor("/api/admin/users?page=2&page_size=2", "GET").items[0].username, "example_user_3");
  assert.equal(fixtureFor("/api/admin/users?q=not-found", "GET").total, 0);
});

test("unknown routes and every non-GET method stay blocked", () => {
  for (const method of ["POST", "PATCH", "PUT", "DELETE"]) {
    assert.equal(fixtureFor("/api/admin/users", method), undefined);
    assert.equal(fixtureFor("/api/admin/departments", method), undefined);
    assert.equal(fixtureFor("/api/sessions", method), undefined);
  }
  assert.equal(fixtureFor("/api/unknown", "GET"), undefined);
  assert.equal(fixtureFor("/api/sessions/unknown/messages", "GET"), undefined);
});
