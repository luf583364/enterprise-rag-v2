import { afterEach, expect, it, vi } from "vitest";
import { activeClarificationResume } from "./clarificationResume";

afterEach(() => { vi.unstubAllGlobals(); });

it.each([
  ["proposal_ref", "displayed_proposal"],
  ["metric_choice_ref", "displayed_metric_choice"],
] as const)("acknowledges one visible completed %s for the current message", (key, receipt) => {
  const ref = "b".repeat(64);
  const state = { pending_route_state_id: "p", resume_token: "r".repeat(32),
    expires_at: new Date(Date.now() + 60000).toISOString(), messageId: "m", [key]: ref };
  const read = () => activeClarificationResume({ s: state }, "s")?.[receipt];
  const node = { dataset: { proposalRef: ref, proposalMessage: "m" },
    getClientRects: () => [{}], innerText: "已展示的方案" };
  const doc = { hidden: false, querySelectorAll: vi.fn(() => [node]) };
  vi.stubGlobal("document", doc);
  vi.stubGlobal("getComputedStyle", () => ({ visibility: "visible" }));
  expect(read()).toEqual({ ref, question: node.innerText });
  doc.hidden = true;
  expect(read()).toBeUndefined();
  doc.hidden = false;
  doc.querySelectorAll.mockReturnValueOnce([]).mockReturnValueOnce([node, node]);
  expect(read()).toBeUndefined();
  expect(read()).toBeUndefined();
  node.dataset.proposalMessage = "stale";
  expect(read()).toBeUndefined();
});
