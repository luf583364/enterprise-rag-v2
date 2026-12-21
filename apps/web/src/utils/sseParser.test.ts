import { describe, expect, it } from "vitest";
import type { AnswerViewModelV2 } from "@shared/answer-view-model";
import type { RouteTerminalStage } from "@/types/events";
import type { OfficeSkillArtifactV1, OfficeSkillRunEventV1 } from "@shared/chat";
import { SseContractError, SseParser } from "./sseParser";

const ROUTE_TERMINAL_STAGES = [
  "routing",
  "authorization",
  "execution",
  "evidence",
  "analysis",
  "delivery",
] as const satisfies readonly RouteTerminalStage[];

describe("SseParser", () => {
  describe("SSE comment heartbeats", () => {
    const start = 'event: start\ndata: {"type":"start","request_id":"r1"}\n\n';
    const done = 'event: done\ndata: {"type":"done","request_id":"r1","latency_ms":1}\n\n';

    it.each([
      [": keep-alive\n\n"],
      [": keep-", "alive\n", "\n"],
      [": keep-alive\r\n\r", "\n"],
      [": first\n: second\n\n: third\n\n"],
    ])("ignores comment-only input (%j)", (...chunks) => {
      const parser = new SseParser();
      expect(parser.feed(start).map(event => event.type)).toEqual(["start"]);
      expect(chunks.flatMap(chunk => parser.feed(chunk))).toEqual([]);
      expect(parser.feed(done).map(event => event.type)).toEqual(["done"]);
      expect(parser.finish()).toEqual([]);
    });

    it("keeps comments outside business sequencing before start and after done", () => {
      const parser = new SseParser();
      expect(parser.feed(": before\n\n" + start + done + ": after\n\n: trailing").map(event => event.type))
        .toEqual(["start", "done"]);
      expect(parser.finish()).toEqual([]);
    });

    it("still requires done at EOF with only comments", () => {
      const parser = new SseParser();
      expect(parser.feed(": keep-alive\n\n: trailing")).toEqual([]);
      expect(() => parser.finish()).toThrow(expect.objectContaining({ code: "stream_incomplete" }));
    });

    it.each([
      ["event: unknown\ndata: {}\n\n", "Unknown SSE event type"],
      ['event: answer_delta\ndata: {"type":"table"}\n\n', "does not match payload type"],
      ['data: {"type":"done"}\n\n', "missing event field"],
      ["id: r1\n\n", "missing event field"],
      ["event: done\n\n", "missing data field"],
    ])("still rejects a malformed business block after a comment (%j)", (block, error) => {
      const parser = new SseParser();
      parser.feed(start);
      expect(() => parser.feed(": keep-alive\n" + block)).toThrow(error);
    });
  });

  it("accepts queued then succeeded office tasks with exact pins and verified artifact identity", () => {
    const parser = new SseParser();
    const queued = officeSkillEvent();
    const succeeded = { ...queued, status: "succeeded", artifacts: [officeArtifact()] };
    const events = parser.feed(officeStart() + officeFrame(queued) + officeFrame(succeeded) +
      'event: done\ndata: {"type":"done","request_id":"office-request","latency_ms":1}\n\n');
    expect(events.slice(1, 3)).toEqual([queued, succeeded]);
    expect(parser.finish()).toEqual([]);
  });

  it.each(["running", "verifying", "failed", "cancelling", "cancelled", "timed_out"])("accepts the %s office state without artifacts", status => {
    const event = { ...officeSkillEvent(), status };
    expect(new SseParser().feed(officeStart() + officeFrame(event))[1]).toEqual(event);
  });

  it.each([
    { status: "ready" }, { contract_version: "office-skill-run.v2" },
    { run_id: 42 }, { session_id: {} }, { error_code: { private: true } },
    { skill_pin: null },
    { skill_pin: { ...officeSkillEvent().skill_pin, revision: 0 } },
    { skill_pin: { ...officeSkillEvent().skill_pin, revision: 1.1 } },
    { skill_pin: { ...officeSkillEvent().skill_pin, skill_id: "unnamespaced" } },
    { skill_pin: { ...officeSkillEvent().skill_pin, skill_version: "latest" } },
    { skill_pin: { ...officeSkillEvent().skill_pin, content_hash: "unverified" } },
    { skill_pin: { ...officeSkillEvent().skill_pin, content_hash: "A".repeat(64) } },
    { status: "succeeded", artifacts: [] },
    { status: "succeeded", artifacts: [officeArtifact()], error_code: "verification_failed" },
    { status: "succeeded", artifacts: [null] },
    { status: "succeeded", artifacts: [{ ...officeArtifact(), verified_content_hash: "candidate" }] },
    { status: "succeeded", artifacts: [{ ...officeArtifact(), sha256: "wrong" }] },
    { status: "succeeded", artifacts: [{ ...officeArtifact(), filename: "../candidate.docx" }] },
    { status: "succeeded", artifacts: [{ ...officeArtifact(), filename: ".." }] },
  ])("rejects malformed office data without emitting it: %j", patch => {
    const parser = new SseParser();
    parser.feed(officeStart());
    expect(() => parser.feed(officeFrame({ ...officeSkillEvent(), ...patch }))).toThrow(SseContractError);
  });

  it.each(["queued", "running", "verifying", "failed", "cancelling", "cancelled", "timed_out"])("never exposes candidate artifacts in %s", status => {
    expect(() => new SseParser().feed(officeStart() + officeFrame({ ...officeSkillEvent(), status, artifacts: [officeArtifact()] }))).toThrow(SseContractError);
  });

  it("rejects office events belonging to a different request", () => {
    expect(() => new SseParser().feed(officeStart() + officeFrame({ ...officeSkillEvent(), request_id: "another-request" }))).toThrow("Office task request identity changed");
  });

  it("keeps office events inside start/error/done sequencing", () => {
    expect(() => new SseParser().feed(officeFrame(officeSkillEvent()))).toThrow(SseContractError);
    for (const tail of [
      'event: error\ndata: {"type":"error","code":"failed","message":"未完成"}\n\n',
      'event: done\ndata: {"type":"done","request_id":"office-request","latency_ms":1}\n\n',
    ]) expect(() => new SseParser().feed(officeStart() + tail + officeFrame(officeSkillEvent()))).toThrow(SseContractError);
  });

  it("accepts one pending report summary before the final answer and rejects premature ready or foreign views", () => {
    const view = answerViewV2("10.00");
    view.artifacts = [{ artifact_id: "report-1", kind: "report", version: "report-snapshot.v4", status: "pending", title: "销售报告", snapshot_ref: { artifact_id: "report-1", revision: 1, artifact_hash: "c".repeat(64) }, available_formats: [], created_at: view.created_at }];
    const event = { type: "report_summary", schema_version: "report-delivery-progress.v1", view_model: view };
    const start = () => { const parser = new SseParser(); parser.feed('event: start\ndata: {"type":"start","request_id":"r1"}\n\n'); return parser; };
    const parser = start();
    expect(parser.feed(`event: report_summary\ndata: ${JSON.stringify(event)}\n\n`)).toEqual([event]);
    expect(() => parser.feed(`event: report_summary\ndata: ${JSON.stringify(event)}\n\n`)).toThrow(SseContractError);
    const finalParser = start();
    finalParser.feed(`event: report_summary\ndata: ${JSON.stringify(event)}\n\n`);
    expect(finalParser.feed(`event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`)).toHaveLength(1);
    for (const badView of [{ ...view, request_id: "foreign" }, { ...view, artifacts: [{ ...view.artifacts[0], status: "ready" }] }]) {
      expect(() => start().feed(`event: report_summary\ndata: ${JSON.stringify({ ...event, view_model: badView })}\n\n`)).toThrow(SseContractError);
    }
  });
  it.each([
    { page: 2, table_id: "doc-a:t1", source_span: "revision:r1:page:2:table:1:chars:80-120" },
    { page: null, table_id: "doc-b:t0", source_span: "revision:r2:body:3:table:chars:10-80" },
  ])("preserves server PDF/DOCX full-revision citation locators ($source_span)", (locator) => {
    const parser = new SseParser();
    parser.feed('event: start\ndata: {"type":"start"}\n\n');
    const event = { type: "citations", items: [{ citation_id: "c1", source_type: "chunk", file_id: "doc-a", file_name: "policy", ...locator }] };
    expect(parser.feed(`event: citations\ndata: ${JSON.stringify(event)}\n\n`)).toEqual([event]);
  });
  it("preserves subject choices and rejects duplicate or fabricated all-choice views", () => {
    const choice = { schema_version: "subject-choice.v1", question: "你指的是哪家公司？",
      options: [{ option_id: "one", label: "样本科技有限公司" }, { option_id: "two", label: "样本材料有限公司" }], all_option_id: "all" };
    const event = { type: "route", route: "clarify", reason: "SUBJECT_CLARIFICATION_REQUIRED", flags: {},
      clarification: { pending_route_state_id: "pending", resume_token: "r".repeat(32), attempt: 1, max_attempts: 3,
        expires_at: "2026-10-14T10:00:00Z", subject_choice: choice } };
    const feed = (value: unknown) => {
      const parser = new SseParser();
      parser.feed('event: start\ndata: {"type":"start"}\n\n');
      return parser.feed(`event: route\ndata: ${JSON.stringify(value)}\n\n`);
    };
    expect(feed(event)).toEqual([event]);
    const menu = { ...event.clarification, subject_choice: undefined, metric_choice_ref: "b".repeat(64) };
    expect(feed({ ...event, clarification: menu })[0]).toMatchObject({ clarification: { metric_choice_ref: menu.metric_choice_ref } });
    for (const extra of [{ proposal_ref: "c".repeat(64) }, { subject_choice: choice }, { metric_choice_ref: null }, { metric_choice_ref: "bad" }]) {
      expect(() => feed({ ...event, clarification: { ...menu, ...extra } })).toThrow(SseContractError);
    }
    expect(() => feed({ ...event, route: "execute", clarification: menu })).toThrow(SseContractError);
    const proposed = { ...event, clarification: { ...event.clarification, subject_choice: undefined, proposal_ref: "a".repeat(64) } };
    expect(feed(proposed)[0]).toMatchObject({ clarification: { proposal_ref: "a".repeat(64) } });
    for (const extra of [{ subject_choice: choice }, { proposal_ref: "bad" }, { proposal_ref: ["a".repeat(64)] }]) {
      expect(() => feed({ ...event, clarification: { ...proposed.clarification, ...extra } })).toThrow(SseContractError);
    }
    for (const invalid of [ { ...choice, options: [choice.options[0], choice.options[0]] },
      { ...choice, options: [choice.options[0]] }, { ...choice, all_option_id: "one" } ]) {
      expect(() => feed({ ...event, clarification: { ...event.clarification, subject_choice: invalid } })).toThrow(SseContractError);
    }
  });
  it.each(["", 'event: start\ndata: {"type":"start"}\n\n', 'event: error\ndata: {"type":"error","code":"unavailable","message":"failed"}\n\n'])("requires done at EOF even for empty/error streams (%s)", (source) => {
    const parser = new SseParser(); parser.feed(source);
    expect(() => parser.finish()).toThrow(expect.objectContaining({ code: "stream_incomplete" }));
  });

  it("preserves CRLF boundaries split across reads and accepts an unterminated done block", () => {
    const parser = new SseParser();
    expect(parser.feed('event: start\r\ndata: {"type":"start"}\r\n\r')).toEqual([]);
    expect(parser.feed('\nevent: done\r\ndata: {"type":"done","request_id":"r1","latency_ms":1}')).toEqual([{ type: "start" }]);
    expect(parser.finish()).toEqual([{ type: "done", request_id: "r1", latency_ms: 1 }]);
  });
  it("dispatches events by explicit SSE event type across chunk boundaries", () => {
    const parser = new SseParser();

    const first = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        'event: answer_delta\ndata: {"type":"answer_delta","content":"hel',
    );
    const second = parser.feed(
      'lo"}\n\n' + 'event: done\ndata: {"type":"done","request_id":"r1","latency_ms":4}\n\n',
    );

    expect(first.map((event) => event.type)).toEqual(["start"]);
    expect(second.map((event) => event.type)).toEqual(["answer_delta", "done"]);
    expect(second[0]).toMatchObject({ type: "answer_delta", content: "hello" });
  });

  it("accepts safe public web citations and rejects unsafe legacy links", () => {
    const publicWeb = {
      citation_id: "web-1",
      source_type: "public_web",
      file_name: "Python 官方文档",
      source_span: "https://docs.python.org/3/",
      preview_text: "Python documentation.",
    };
    const parser = new SseParser();
    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        `event: citations\ndata: ${JSON.stringify({ type: "citations", items: [publicWeb] })}\n\n`,
    );

    expect(events[1]).toMatchObject({ type: "citations", items: [publicWeb] });

    for (const source_span of ["http://example.com", "https://user:secret@example.com"]) {
      const unsafe = new SseParser();
      expect(() =>
        unsafe.feed(
          'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
            `event: citations\ndata: ${JSON.stringify({
              type: "citations",
              items: [{ ...publicWeb, source_span }],
            })}\n\n`,
        ),
      ).toThrow("Invalid legacy Citation item");
    }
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

  it("validates native temporary attachment citations in AnswerViewModelV1", () => {
    const view = {
      schema_version: "answer-view-model.v1",
      request_id: "r1",
      content_hash: "a".repeat(64),
      blocks: [],
      citations: [
        {
          schema_version: "citation-item.v2",
          citation_id: "c-att",
          evidence_id: "e-att",
          source_type: "temporary_attachment",
          file_id: "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        },
      ],
    };
    const parser = new SseParser();

    expect(
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
      )[1],
    ).toMatchObject({ type: "answer_view", view_model: view });

    const invalidSource = new SseParser();
    expect(() =>
      invalidSource.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: answer_view\ndata: ${JSON.stringify({
            type: "answer_view",
            view_model: {
              ...view,
              citations: [{ ...view.citations[0], source_type: "unknown" }],
            },
          })}\n\n`,
      ),
    ).toThrow("Invalid Citation item");

    const missingLocator = new SseParser();
    expect(() =>
      missingLocator.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: answer_view\ndata: ${JSON.stringify({
            type: "answer_view",
            view_model: {
              ...view,
              citations: [{ ...view.citations[0], file_id: null }],
            },
          })}\n\n`,
      ),
    ).toThrow("Invalid Citation item");
  });

  it("version-dispatches AnswerViewModelV2 without coercing Decimal strings", () => {
    const parser = new SseParser();
    const view = answerViewV2("14204779443.75");

    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
    );

    const event = events[1];
    expect(event.type).toBe("answer_view");
    if (
      event.type !== "answer_view" ||
      event.view_model.schema_version !== "answer-view-model.v2"
    ) {
      throw new Error("expected AnswerViewModelV2");
    }
    const block = event.view_model.blocks[0];
    expect(block.kind).toBe("metric_grid");
    if (block.kind !== "metric_grid") throw new Error("expected metric grid");
    expect(block.items[0].value).toBe("14204779443.75");
    expect(typeof block.items[0].value).toBe("string");
  });

  it("rejects a numeric Decimal value in AnswerViewModelV2", () => {
    const parser = new SseParser();

    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: answer_view\ndata: ${JSON.stringify({
            type: "answer_view",
            view_model: answerViewV2(14204779443.75),
          })}\n\n`,
      ),
    ).toThrow("Invalid exact AnswerViewModelV2 value");
  });

  it("accepts V2 report artifact/actions blocks and validates its inline KPI summary", () => {
    const reportHash = "d".repeat(64);
    const view = answerViewV2("45508950");
    view.blocks.push(
      {
        block_id: "report-artifact",
        kind: "artifact",
        order: 2,
        binding: {
          claim_ids: [],
          data_view_ids: [],
          comparison_matrix_ids: [],
          calculation_ids: [],
          limitation_ids: [],
          evidence_ids: [],
        },
        citation_ids: [],
        visibility: "primary",
        artifact_id: "report-sales-day",
        artifact_kind: "report",
        title: "销售日报",
        status: "ready",
        open_mode: "drawer",
      },
      {
        block_id: "report-actions",
        kind: "actions",
        order: 3,
        binding: {
          claim_ids: [],
          data_view_ids: [],
          comparison_matrix_ids: [],
          calculation_ids: [],
          limitation_ids: [],
          evidence_ids: [],
        },
        citation_ids: [],
        visibility: "primary",
        actions: [
          {
            action_id: "open-report",
            action_type: "open_artifact",
            label: "打开报表",
            enabled: true,
            target_artifact_id: "report-sales-day",
          },
        ],
      },
    );
    view.artifacts = [
      {
        artifact_id: "report-sales-day",
        kind: "report",
        version: "report-snapshot.v4",
        title: "销售日报",
        status: "ready",
        snapshot_ref: {
          artifact_id: "report-sales-day",
          revision: 1,
          artifact_hash: reportHash,
        },
        available_formats: ["html"],
        created_at: "2026-09-08T09:00:00+08:00",
      },
    ];
    view.report_summary = {
      schema_version: "report-inline-summary.v1",
      snapshot_ref: {
        schema_version: "versioned-artifact-ref.v1",
        artifact_id: "report-sales-day",
        artifact_schema_version: "report-snapshot.v4",
        revision: 1,
        artifact_hash: reportHash,
      },
      report_family: "sales_standard_v1",
      period_label: "2025-11-25 销售日报",
      quality: "complete",
      kpis: [
        {
          metric_id: "sales_order_count",
          label: "销售订单数",
          raw_decimal_string: "76",
          display_value: "76",
          unit: "count",
          status: "ready",
        },
        {
          metric_id: "sales_amount_total",
          label: "销售总额",
          raw_decimal_string: "45508950",
          display_value: "45,508,950.00",
          unit: "CNY",
          status: "ready",
        },
        {
          metric_id: "sales_actual_payable_total",
          label: "实际应付总额",
          raw_decimal_string: "45508950",
          display_value: "45,508,950.00",
          unit: "CNY",
          status: "ready",
        },
      ],
      limitations: [],
    };
    const parser = new SseParser();

    const events = parser.feed(
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
        `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
    );

    const event = events[1];
    expect(event.type).toBe("answer_view");
    if (
      event.type !== "answer_view" ||
      event.view_model.schema_version !== "answer-view-model.v2"
    ) {
      throw new Error("expected AnswerViewModelV2");
    }
    expect(event.view_model.report_summary?.kpis.map((item) => item.metric_id)).toEqual([
      "sales_order_count",
      "sales_amount_total",
      "sales_actual_payable_total",
    ]);

    const mismatched = new SseParser();
    view.report_summary.snapshot_ref.artifact_hash = "e".repeat(64);
    expect(() =>
      mismatched.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: answer_view\ndata: ${JSON.stringify({ type: "answer_view", view_model: view })}\n\n`,
      ),
    ).toThrow("Invalid inline report summary");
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

  it.each(ROUTE_TERMINAL_STAGES)(
    "validates and preserves the %s route terminal stage",
    (terminalStage) => {
      const parser = new SseParser();
      const events = parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          `event: route\ndata: ${JSON.stringify({
            type: "route",
            route: "doc",
            reason: "TERMINAL_FAILURE",
            flags: {},
            terminal_stage: terminalStage,
          })}\n\n`,
      );

      expect(events[1]).toMatchObject({ type: "route", terminal_stage: terminalStage });
    },
  );

  it("accepts missing or null route terminal stage projections", () => {
    const start =
      'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n';
    const missing = new SseParser().feed(
      start + 'event: route\ndata: {"type":"route","route":"doc","reason":"","flags":{}}\n\n',
    );
    const explicitNull = new SseParser().feed(
      start +
        'event: route\ndata: {"type":"route","route":"doc","reason":"","flags":{},"terminal_stage":null}\n\n',
    );

    expect(missing[1]).not.toHaveProperty("terminal_stage");
    expect(explicitNull[1]).toMatchObject({ type: "route", terminal_stage: null });
  });

  it("rejects an unknown non-null route terminal stage", () => {
    const parser = new SseParser();

    expect(() =>
      parser.feed(
        'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n' +
          'event: route\ndata: {"type":"route","route":"doc","reason":"TERMINAL_FAILURE","flags":{},"terminal_stage":"planning"}\n\n',
      ),
    ).toThrow("Invalid route terminal stage");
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

function officeArtifact(): OfficeSkillArtifactV1 {
  return { artifact_id: "office-artifact", filename: "合成会议.docx", media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    size_bytes: 1024, sha256: "b".repeat(64), verified_content_hash: "c".repeat(64) };
}
function officeSkillEvent(): OfficeSkillRunEventV1 {
  return { type: "office_skill_run", contract_version: "office-skill-run.v1", request_id: "office-request", run_id: "office-run", session_id: "office-session",
    status: "queued", skill_pin: { skill_id: "office.meeting-minutes", revision: 1, skill_version: "1.0.0", content_hash: "a".repeat(64) }, artifacts: [], error_code: null };
}
function officeFrame(event: unknown): string { return `event: office_skill_run\ndata: ${JSON.stringify(event)}\n\n`; }
function officeStart(): string { return 'event: start\ndata: {"type":"start","request_id":"office-request","session_id":"office-session","timestamp":"2026-10-22T12:00:00Z"}\n\n'; }

it("accepts verified workbook counts and rejects unverified or malformed summaries", () => {
  const workbook_summary = { input_rows: 7, output_rows: 3, matched_count: 2, changed_count: 2, unresolved_count: 1 };
  const event = { ...officeSkillEvent(), status: "succeeded", artifacts: [officeArtifact()], workbook_summary };
  const parser = new SseParser();
  parser.feed(officeStart());
  expect(parser.feed(officeFrame(event))[0]).toMatchObject({ workbook_summary });
  for (const invalid of [
    { ...event, status: "running", artifacts: [] },
    { ...event, workbook_summary: { ...workbook_summary, unresolved_count: -1 } },
    { ...event, workbook_summary: { ...workbook_summary, matched_count: true } },
  ]) {
    const checker = new SseParser();
    checker.feed(officeStart());
    expect(() => checker.feed(officeFrame(invalid))).toThrow();
  }
});

function answerViewV2(value: string | number): AnswerViewModelV2 {
  return {
    schema_version: "answer-view-model.v2",
    view_model_id: "answer-view-1",
    revision: 1,
    delivery_plan_ref: {
      schema_version: "versioned-artifact-ref.v1",
      artifact_id: "delivery-plan-1",
      artifact_schema_version: "delivery-plan.v2",
      revision: 1,
      artifact_hash: "b".repeat(64),
    },
    request_id: "r1",
    trace_id: "r1",
    status: "ready",
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    blocks: [
      {
        block_id: "metric-grid-1",
        kind: "metric_grid",
        order: 1,
        binding: {
          claim_ids: [],
          data_view_ids: [],
          comparison_matrix_ids: [],
          calculation_ids: ["calculation-1"],
          limitation_ids: [],
          evidence_ids: ["evidence-1"],
        },
        citation_ids: ["citation-1"],
        visibility: "primary",
        items: [
          {
            metric_id: "sales_amount_total",
            label: "sales_amount_total",
            value_type: "decimal",
            value,
            formatted_value: String(value),
            trend: "unknown",
            calculation_id: "calculation-1",
            evidence_ids: ["evidence-1"],
          },
        ],
      },
    ],
    citations: [
      {
        schema_version: "evidence-safe-citation.v2",
        citation_id: "citation-1",
        evidence_id: "evidence-1",
        source_type: "analytics",
        source_label_key: "sales_order_analytics",
      },
    ],
    artifacts: [],
    capabilities: [],
    reason_codes: ["ANALYTICS_VERIFIED"],
    created_at: "2026-08-24T00:00:00Z",
    content_hash: "a".repeat(64),
  };
}
