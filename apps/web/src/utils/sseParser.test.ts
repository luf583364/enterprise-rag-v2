import { describe, expect, it } from "vitest";
import { SseContractError, SseParser } from "./sseParser";

describe("SseParser", () => {
  it("dispatches events by explicit SSE event type across chunk boundaries", () => {
    const parser = new SseParser();

    const first = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: answer_delta\ndata: {"type":"answer_delta","content":"hel',
    );
    const second = parser.feed('lo"}\n\n' + 'event: done\ndata: {"type":"done","request_id":"r1","latency_ms":4}\n\n');

    expect(first.map((event) => event.type)).toEqual(["start"]);
    expect(second.map((event) => event.type)).toEqual(["answer_delta", "done"]);
    expect(second[0]).toMatchObject({ type: "answer_delta", content: "hello" });
  });

  it("rejects payloads whose type does not match the SSE event name", () => {
    const parser = new SseParser();

    expect(() =>
      parser.feed('event: route\ndata: {"type":"answer_delta","content":"wrong"}\n\n'),
    ).toThrow(SseContractError);
  });

  it("parses retrieval and citations events by explicit event name", () => {
    const parser = new SseParser();

    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: retrieval\ndata: {"type":"retrieval","planner":"table_fact_first_vector_fallback","table_fact_hits":1,"vector_hits":2,"rerank_hits":0}\n\n' +
        'event: citations\ndata: {"type":"citations","items":[{"citation_id":"c1","source_type":"table_fact","file_id":"f1","preview_text":"source"}]}\n\n',
    );

    expect(events.map((event) => event.type)).toEqual(["start", "retrieval", "citations"]);
    expect(events[1]).toMatchObject({ type: "retrieval", table_fact_hits: 1, vector_hits: 2 });
    expect(events[2]).toMatchObject({
      type: "citations",
      items: [{ citation_id: "c1", source_type: "table_fact" }],
    });
  });

  it("validates and preserves authorized resource selection trace metadata", () => {
    const parser = new SseParser();
    const selection = {
      schema_version: "resource-selection-trace.v1",
      selection_mode: "auto",
      strategy: "deterministic_ranked",
      outcome: "selected",
      selector_version: "authorized-resource-selector.v1",
      catalog_hash: "a".repeat(64),
      hard_scope_applied: false,
      candidate_count: 4,
      selected_count: 1,
      max_selected: 3,
      selected_resources: [{ resource_id: "kb-procurement", name: "采购制度" }],
      searched_resource_ids: ["kb-procurement"],
      hit_resource_ids: ["kb-procurement"],
      failed_resource_ids: [],
      reason_codes: ["RESOURCE_SELECTION_DETERMINISTIC"],
      duration_ms: 2,
    };

    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        `event: retrieval\ndata: ${JSON.stringify({
          type: "retrieval",
          planner: "table_fact_first_vector_fallback",
          table_fact_hits: 0,
          vector_hits: 2,
          rerank_hits: 0,
          resource_selection: selection,
        })}\n\n`,
    );

    expect(events[1]).toMatchObject({
      type: "retrieval",
      resource_selection: {
        selection_mode: "auto",
        selected_resources: [{ resource_id: "kb-procurement", name: "采购制度" }],
      },
    });
  });

  it("rejects malformed authorized resource selection trace metadata", () => {
    const parser = new SseParser();

    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: retrieval\ndata: ${JSON.stringify({
            type: "retrieval",
            planner: "table_fact_first_vector_fallback",
            table_fact_hits: 0,
            vector_hits: 0,
            rerank_hits: 0,
            resource_selection: {
              schema_version: "unknown",
              selection_mode: "auto",
              outcome: "selected",
              selector_version: "",
              catalog_hash: "unsafe",
              candidate_count: 1,
              selected_count: 1,
              selected_resources: [],
              searched_resource_ids: [],
              hit_resource_ids: [],
              failed_resource_ids: [],
              reason_codes: [],
              duration_ms: -1,
            },
          })}\n\n`,
      ),
    ).toThrow("Invalid resource selection trace");
  });

  it("rejects answer_delta after error", () => {
    const parser = new SseParser();

    parser.feed('event: error\ndata: {"type":"error","code":"x","message":"failed"}\n\n');

    expect(() =>
      parser.feed('event: answer_delta\ndata: {"type":"answer_delta","content":"late"}\n\n'),
    ).toThrow("answer_delta emitted after error");
  });

  it("parses one final answer_view before done and rejects duplicates", () => {
    const parser = new SseParser();
    const view = {
      schema_version: "answer-view-model.v1",
      request_id: "r1",
      content_hash: "a".repeat(64),
      blocks: [],
      citations: [],
    };

    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
    );

    expect(events[1]).toMatchObject({
      type: "answer_view",
      view_model: { request_id: "r1" },
    });
    expect(() =>
      parser.feed(
        `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
      ),
    ).toThrow("answer_view emitted more than once");
  });

  it("rejects answer_view after error", () => {
    const parser = new SseParser();
    parser.feed('event: error\ndata: {"type":"error","code":"x","message":"failed"}\n\n');

    expect(() =>
      parser.feed(
        `event: answer_view\ndata: ${JSON.stringify({
          type: "answer_view",
          view_model: {
            schema_version: "answer-view-model.v1",
            request_id: "r1",
            content_hash: "a".repeat(64),
            blocks: [],
            citations: [],
          },
        })}\n\n`,
      ),
    ).toThrow("answer_view emitted after error");
  });

  it("preserves optional governed table presentation metadata", () => {
    const parser = new SseParser();
    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: table\ndata: {"type":"table","columns":["订单号"],"rows":[["RD1"]],"presentation":{"version":"table-presentation.v1","progressive_reveal":true,"row_batch_size":1}}\n\n',
    );

    expect(events[1]).toMatchObject({
      type: "table",
      presentation: { version: "table-presentation.v1", progressive_reveal: true },
    });
  });

  it("validates and preserves governed table source metadata", () => {
    const parser = new SseParser();
    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: table\ndata: {"type":"table","columns":["order_id"],"rows":[["RD1"]],"source":{"version":"table-source.v1","source_kind":"database","source_profile":"production","source_id":"sales_db","source_name":"sales_db"}}\n\n',
    );

    expect(events[1]).toMatchObject({
      type: "table",
      source: {
        version: "table-source.v1",
        source_kind: "database",
        source_profile: "production",
        source_id: "sales_db",
        source_name: "sales_db",
      },
    });
  });

  it("rejects malformed governed table source metadata", () => {
    const parser = new SseParser();
    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          'event: table\ndata: {"type":"table","columns":[],"rows":[],"source":{"version":"unknown","source_kind":"database","source_profile":"production","source_id":""}}\n\n',
      ),
    ).toThrow("Invalid table source metadata");
  });

  it("rejects unsupported table presentation metadata", () => {
    const parser = new SseParser();
    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          'event: table\ndata: {"type":"table","columns":[],"rows":[],"presentation":{"version":"unknown","progressive_reveal":true,"row_batch_size":0}}\n\n',
      ),
    ).toThrow("Unsupported table presentation version");
  });

  it("validates and preserves a QR-09 clarification credential", () => {
    const parser = new SseParser();
    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: route\ndata: {"type":"route","route":"clarify","reason":"ROUTE_PLAN_CLARIFY","flags":{},"clarification":{"pending_route_state_id":"pending-1","resume_token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","attempt":1,"max_attempts":2,"expires_at":"2026-07-22T12:00:00Z"}}\n\n',
    );

    expect(events[1]).toMatchObject({
      type: "route",
      clarification: {
        pending_route_state_id: "pending-1",
        attempt: 1,
        max_attempts: 2,
      },
    });
  });

  it("rejects malformed QR-09 clarification credentials", () => {
    const parser = new SseParser();
    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          'event: route\ndata: {"type":"route","route":"clarify","reason":"ROUTE_PLAN_CLARIFY","flags":{},"clarification":{"pending_route_state_id":"pending-1","resume_token":"short","attempt":3,"max_attempts":2,"expires_at":"invalid"}}\n\n',
      ),
    ).toThrow("Invalid route clarification credential");
  });

  it("rejects events after done", () => {
    const parser = new SseParser();

    parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: done\ndata: {"type":"done","request_id":"r1","latency_ms":1}\n\n',
    );

    expect(() =>
      parser.feed('event: warning\ndata: {"type":"warning","code":"late","message":"late"}\n\n'),
    ).toThrow("event emitted after done");
  });
});
