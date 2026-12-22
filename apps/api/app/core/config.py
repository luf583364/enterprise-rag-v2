"""Single source of configuration (cf. V1 config_loader, but typed via pydantic-settings).

Reads .env from the repo root. Feature flags default off; flip them per phase.
"""

from __future__ import annotations

from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.network_policy.targets import DestinationPolicy
from app.domain.network_policy.contracts import AttachmentModelPreauthorizationRuleV1

# repo root = enterprise-rag-v2/ (this file is apps/api/app/core/config.py)
_REPO_ROOT = Path(__file__).resolve().parents[4]
PLACEHOLDER_API_KEY = "change_me"


def deployment_api_key_configured(value: object) -> bool:
    """One SSOT for enabling the legacy deployment-admin compatibility seam."""

    normalized = str(value or "").strip()
    return bool(normalized and normalized != PLACEHOLDER_API_KEY)


class FeatureFlags(BaseSettings):
    """V2 rollout flags. Old behavior is not removed until a flag's rollout completes."""

    model_config = SettingsConfigDict(
        env_prefix="FF_V2_", env_file=_REPO_ROOT / ".env", extra="ignore"
    )

    chat_api: bool = False
    bounded_chat_agent_v1: bool = False
    bounded_supervisor_v1: bool = False
    supervisor_report_specialist_v1: bool = False
    material_lookup_v1: bool = False
    bounded_supervisor_stop_v1: bool = False
    bounded_goal_selection_v1: bool = False
    # Owner-approved content-only answers; dates stay unknown and explicitly limited.
    knowledge_undated_content_v1: bool = False
    knowledge_content_topic_match_v1: bool = False
    subject_clarification_v1: bool = False
    goal_fact_partial_delivery_v1: bool = False
    goal_analysis_quality_v1: bool = False
    goal_document_synthesis_v1: bool = False
    kb_document_binary_full_text_v1: bool = False
    # Local STDIO inspection through existing authenticated GET APIs only.
    # Disabling this adapter leaves API/UI/query behavior unchanged.
    mcp_readonly_v1: bool = False
    # Four bounded document mutations through existing API/idempotency controls.
    mcp_document_operations_v1: bool = False
    # Versioned model configuration; management does not grant data egress.
    model_access_v1: bool = False
    cloud_catalog_metadata_v1: bool = False
    # Read-only projection of environment answer models; never imports credentials.
    model_environment_sync_v1: bool = False
    network_modes_v1: bool = False
    # Deployment-scoped attachment use; all source and per-call network checks remain mandatory.
    attachment_model_preauth_v1: bool = False
    # Per-conversation answer-model selection over the existing controlled
    # session binding; disabling it returns new requests to the published default.
    conversation_model_selection: bool = False
    web_search_v1: bool = False
    # Model-backed concise titles for actor-owned conversations. It reads only
    # the submitted first question, never attachment bytes or business data;
    # disabling it keeps the existing session and chat paths unchanged.
    conversation_title_generation_v1: bool = False
    # Actor/session-bound temporary file analysis for chat. Uploads are parsed
    # into bounded untrusted model context; disabling it refuses attachment
    # uploads/references without changing ordinary text chat.
    chat_attachments_v1: bool = False
    # Durable, actor/session-bound background processing for chat attachments.
    # It requires the base attachment capability and SQLite; disabling it keeps
    # the synchronous upload route available as the compatibility path.
    chat_attachment_async_jobs: bool = False
    # Owned catalog UI/API; revocation and write tracking remain active on rollback.
    chat_attachment_catalog: bool = False
    # Attachment full-text analysis is scoped to actor/session-owned temporary
    # files. It requires chat ingress, owned attachments, QueryEnvelope,
    # server session memory, and SQLite; disabling it restores the existing
    # per-file bounded direct-read attachment path.
    chat_attachment_full_text_analysis_v1: bool = False
    attachment_order_calculation_v1: bool = False
    # Verified attachment records and document template; no new data access.
    attachment_document_template_v1: bool = False
    attachment_analysis_reuse_v1: bool = False
    # Precise clause/block questions over actor/session-owned temporary
    # attachments. It is additive to full-text analysis and remains off until
    # the governed retrieval, Evidence, Analysis, and Delivery path is ready.
    chat_attachment_targeted_retrieval_v1: bool = False
    context: bool = False
    # Shared top-level conversation context. Kept separate from the existing
    # context flag so the RAG compatibility rollout can be reversed alone.
    shared_context_tool: bool = False
    # RAGFlow-style conversation-memory actions (recall / verification /
    # correction) are additionally gated. Turning this off returns to the
    # pre-shared-context RAG chain without changing its memory, logs, or SSE.
    conversation_memory_actions: bool = False
    # Actor-owned, revisioned, idempotent server session persistence. This is
    # only the storage foundation in QR-02; QR-03 controls memory read cutover.
    server_session_memory: bool = False
    # Budget-driven atomic context assembly. Query Routing keeps complete
    # memory rounds and Analysis keeps complete Evidence items; disabling it
    # restores the prior selection and prompt assembly paths unchanged.
    context_budget_assembly: bool = False
    # Batch 02 compiler/controller seam. It remains disabled until a later
    # orchestrator wires signed plans into the chat path.
    agent_run_planner: bool = False
    # Batch 03 scheduler and tool-envelope boundary. It stays isolated from
    # the live chat path until Evidence verification is available.
    executor: bool = False
    # Batch 03 Evidence Bundle assembly. Individual tools cannot expose an
    # answer; this flag only enables the verified internal hand-off.
    evidence_bundle: bool = False
    # Batch 04 deterministic sufficiency and bounded delta-replan seam.
    evidence_judge: bool = False
    # Batch 04 claim verification and immutable verified analysis snapshot.
    verified_snapshot: bool = False
    # Batch 04 VAS-only inline/report delivery planning.
    agent_run_delivery: bool = False
    table_facts: bool = False
    # Immutable KB Revision/ContentVersion/ChangeJob management path. It
    # requires SQLite at the current schema head and only records governed
    # control-plane metadata; disabling it restores the legacy write path.
    knowledge_base_release_pipeline: bool = False
    # Human-review-only first-release profile suggestion. It requires the
    # immutable release pipeline and reads only candidate-manifest documents;
    # off restores the original blank manual profile form.
    knowledge_base_profile_autodraft: bool = False
    # Request-local KB Release snapshot pinning. It requires the immutable
    # release pipeline and governed Query Routing/Scope/Resource seams; off
    # keeps the existing active-index resolution and legacy fallback path.
    knowledge_base_snapshot_pinning: bool = False
    # Current-user read-only KB catalog. It requires Resource Authorization V2
    # and immutable Releases, intersects read/query capabilities with QUERY
    # Grants, and exposes only Active Release metadata. Off removes this route.
    knowledge_base_read_view: bool = False
    # Platform managers may view every valid published KB in the read-only
    # administration catalog. This never grants retrieval ScopeGrant access;
    # disabling it restores the ordinary per-resource QUERY Grant projection.
    platform_manager_all_published_kb_read: bool = False
    # Authorized Profile semantic routing. It requires release snapshots and
    # the existing authorized resource seam; off preserves lexical selection.
    knowledge_base_semantic_routing_v1: bool = False
    # Exact model/grade/standard identifiers supplement semantic retrieval.
    # Off restores the previous vector-only candidate ordering.
    identifier_hybrid_retrieval: bool = False
    # Structure-preserving Markdown parser and chunker. Off restores the
    # legacy TextParser + block-packing path exactly; existing indexes remain
    # readable but must be rebuilt to gain the new boundaries.
    markdown_structural_ingestion: bool = False
    # Local, deterministic XLSX safety inspection and structure diagnostics.
    # It never executes formulas/macros or calls external services; disabling
    # it keeps the existing openpyxl parser and current index behavior.
    enhanced_xlsx_normalization: bool = False
    # Deterministic PDF margin-noise governance. It removes only repeated
    # headers/footers and page markers before chunking; off preserves the
    # previous embedded-text parser and existing index behavior.
    pdf_layout_noise_filter: bool = False
    # Demand-driven GLM-OCR enrichment. The text-first parser remains the
    # decision owner; this only enables provider calls for scanned/image PDFs,
    # image uploads, and individually detected low-quality PDF pages.
    glm_ocr_ingestion: bool = False
    db: bool = False
    # Governed sales/logistics analytics over the owner-approved Oracle
    # bindings. It requires QuerySpec, ScopeGrant, DataProfile, read-only
    # enforcement, Evidence verification and the five-layer runtime. Off
    # preserves the existing SQLite/legacy business compatibility paths.
    sales_logistics_analytics_v1: bool = False
    sales_provider_v1: bool = False
    sales_publication_refresh_v1: bool = False
    # Shared typed LF query ingress; the existing five-layer execution stays authoritative.
    controlled_data_api_v1: bool = False
    period_data_snapshots_v1: bool = False
    # Existing LF logistics metrics through the shared query/rule boundaries.
    controlled_logistics_data_v1: bool = False
    lf_order_shipment_detail_v1: bool = False
    lf_order_grade_detail_v1: bool = False
    product_linkage_v1: bool = False
    attachment_shipment_continuation_v1: bool = False
    foreign_trade_dashboard_v1: bool = False
    # BI 与聊天月度解读；只消费本次已验证证据，关闭恢复原期间合计。
    sales_bi_summary_v1: bool = False
    # 自适应分析/DataView/同年半年比较；仅本次核验结果，关闭恢复原完整投影。
    analysis_delivery_composition_v1: bool = False
    analytics_explanation_v1: bool = False
    analytics_summary_egress_v1: bool = False
    # One execution loop; business inputs additionally require the local-only gate below.
    dynamic_analysis_execution_v1: bool = False
    # Local-only approved monthly planning inputs; no production approval issuer by default.
    business_planning_inputs_v1: bool = False
    # Canonical per-rule grants and lifecycle; never bypasses source or field controls.
    data_query_rule_access_v1: bool = False
    # 自定义角色归档/恢复/归档内删除；仅角色控制面，不放宽平台管理权限或审计。
    role_archive_v1: bool = False
    # Phase 1 销售日报、周报、月报与临时报表 V4 写入入口；依赖可信路由、
    # ScopeGrant、RoutePlan、销售分析和 DeliveryView，只读取已授权业务证据；
    # 关闭后恢复固定销售月报 V3 写入与旧报表只读路径。
    governed_standard_reports_v1: bool = False
    # Versioned sales periods and verified-summary/report interaction.
    sales_report_interaction_v1: bool = False
    # Phase 3 独立物流日报、周报、月报入口；依赖已批准的精确物流 SourceBinding、
    # 1900 日期策略、只读执行和标准报表五层闭包；只读授权物流聚合字段；关闭后拒绝
    # logistics_standard_v1 报表且不影响销售报表。Owner 口径未批准前必须保持 false。
    governed_logistics_reports_v1: bool = False
    # Phase 2 报表计划、运行和站内投递控制面；依赖受治理标准报表 V1 与已授权的
    # Owner/组织/部门/收件人范围，不直接读取业务表；关闭后停止新调度并保留历史只读。
    governed_report_schedules_v1: bool = False
    # Deterministic answer-facing table labels, formats and progressive reveal
    # metadata. It runs only after DB result policy; off emits the legacy table.
    table_presentation_v1: bool = False
    # Exact-name, parameterized waybill lookup. It is independently reversible
    # and never enables arbitrary filters or free-form SQL.
    driver_waybill_lookup_v1: bool = False
    # Same-year compact Chinese date ranges and the bounded "销售数据" alias.
    # Disabled mode refuses the new form instead of widening it to a year.
    compact_date_range_v1: bool = False
    # Domain-governed relative periods: business analytics/reporting use the
    # source cutoff, while knowledge documents use the request timestamp in
    # the declared user timezone. Neither path reads an unbound server clock.
    relative_time_v1: bool = False
    # Deterministic replies to narrow current-date/time questions. It reads
    # only QueryEnvelope.received_at and the declared timezone, never customer
    # data, knowledge bases, or model output; off restores ordinary chat.
    current_time_direct_answer_v1: bool = False
    observability: bool = False
    operation_recording_required_v1: bool = False
    message_feedback_v1: bool = False
    notification_center_v1: bool = False
    operation_snapshot_export_v1: bool = False
    # Private, short-lived Fixed E0 evaluation scope proof. Requires ordinary
    # observability and governed selected scope; off writes no private record.
    # QR-04 typed parent-child lineage. Requires the observability sink; it
    # records only bounded schema/hash/ref/count/reason/status/duration fields.
    trace_lineage: bool = False
    # QR-05 encrypted, actor-projected replay capture. Requires SQLite and a
    # separately supplied REPLAY_ENCRYPTION_KEY; it never bypasses read audit.
    restricted_replay: bool = False
    # QR-06 trusted ingress envelope. Requires authenticated identity,
    # actor-owned sessions, an active verified release, and frozen registries.
    # Turning it off restores the existing ChatRequest entry path unchanged.
    query_envelope_v1: bool = False
    # QR-08 governed semantic Goal construction. It consumes the one shared
    # ContextPacket and stops before Execution; off preserves the old router.
    goal_routing_v1: bool = False
    # Dedicated GLM-5.1 structured understanding for Query Routing. It only
    # emits the bounded UnderstandingCandidate and cannot access data/tools;
    # off restores the previous shared-generator understanding instance.
    query_understanding_brain_v1: bool = False
    # Versioned administrator-published entity dictionary. It overlays only
    # immutable releases on the governed registry; drafts never enter Query
    # Routing. Requires SQLite, QueryEnvelope, GoalRouting and ScopeGrant.
    entity_registry_v1: bool = False
    entity_associations_v1: bool = False
    # Exposes only the owner-approved sales-customer logical field to the
    # entity-registry administration UI and validation/compiler boundary. It
    # never exposes physical database details or enables arbitrary filters;
    # disabling it restores the deny-all field catalogue.
    entity_registry_sales_customer_binding_v1: bool = False
    # UI-01 makes /api/chat the sole interactive ingress. It passes only a
    # non-authoritative workspace preference into Query Routing; disabling it
    # keeps legacy clients and their workspace preflight path available.
    unified_chat_ingress_v1: bool = False
    # QR-08 request-scoped authorization intersection. It may only narrow
    # Goals/resources and cannot bypass role, source, row or field policies.
    authorized_scope_grant: bool = False
    # Shadow-only Resource Authorization V2 management/diagnostics. It reads
    # canonical identity and the existing KB grant authority, never changes
    # normal chat, ScopeGrant, release selection, or owner/shared behavior.
    resource_authorization_v2: bool = False
    # Explicit super-admin and actor/department QUERY grants for registered
    # database sources, using the existing resource authorization authority.
    enterprise_resource_authorization_v1: bool = False
    # Batch 5 runtime truth selector. This is deliberately independent from
    # resource_authorization_v2: the latter enables the V2 control-plane,
    # while this value selects legacy, sidecar shadow, or fail-closed enforce
    # behavior for ordinary USER_QUERY authorization.
    resource_authorization_runtime_mode: Literal["legacy", "shadow", "enforce"] = "legacy"
    # Admit active logical knowledge bases into the governed source catalog.
    # Existing role/request intersections still authorize every request; off
    # restores the static AgentRun YAML registry exactly.
    dynamic_kb_scope_catalog: bool = False
    # Execution-layer authorized resource routing. It consumes only a verified
    # ScopeGrant and the active safe KB catalog; off restores the legacy single
    # kb_id retrieval path without changing authorization, SSE, or citations.
    authorized_resource_routing: bool = False
    # Multi-KB raw recall followed by one global batch rerank. It requires the
    # existing authorized resource route, pinned ScopeGrant/Release lineage,
    # and retains Coverage/Evidence/Citation governance. Off restores per-KB rerank.
    global_kb_rerank_v1: bool = False
    # Bind unregistered deterministic record queries to already-authorized
    # file resources before execution; off restores DB/explicit-file routing.
    automatic_record_source_binding_v1: bool = False
    # Grade-based record queries require order/sales dates and governed source bindings.
    record_range_lookup_v1: bool = False
    # Approved operational Oracle range query; requires its independent profile binding.
    governed_order_range_lookup_v1: bool = False
    # QR-only semantic catalog/compact proposals and stateful reply actions; no new data access.
    semantic_task_context_v1: bool = False
    supervisor_analysis_clarification_v1: bool = False
    # Recover only the current login's existing pending state; never execute a task.
    pending_task_recovery_v1: bool = False
    # QR-09 actor/session-bound, expiring and bounded clarification state.
    # Off preserves the existing stateless clarification behavior.
    pending_route_state: bool = False
    # QR-11 makes a validated RoutePlan authoritative at the Execution seam.
    # Off is the one-switch rollback to the existing router and execution path.
    route_plan_v1: bool = False
    # Opt-in v2 multi-goal candidate and document-identity clarification at
    # the existing QR boundary. It never dispatches v3/v4 plans to Execution.
    multi_goal_route_entry_v1: bool = False
    # Task 5: bind Goals directly; off preserves the legacy projection seam.
    goal_execution_resolution_v1: bool = False
    # P5 permits the same PlanExecutor to consume verified v3 Goal node scopes.
    # Off rejects that method without changing V1/V2 execution or chat routing.
    multi_goal_execution_v1: bool = False
    # Existing Goal capability admission and one bounded read-only retrieval recovery.
    goal_execution_feedback_v1: bool = False
    # Keep original scope/budget while retrying transient retrieval serially.
    goal_execution_adaptive_recovery_v1: bool = False
    # Bind supported typed Goal outputs to governed knowledge inputs.
    goal_result_binding_v1: bool = False
    # V3 instance-bound order lookup through the reviewed runtime QueryCatalog.
    multi_goal_order_lookup_v1: bool = False
    # Delivery reports reference verified dependency sections; no source access.
    multi_goal_report_delivery_v1: bool = False
    # Persist only verified dependency reports as scoped immutable HTML artifacts.
    multi_goal_report_artifact_v1: bool = False
    # Seal reviewed per-document business dates to a KB Release sidecar; off
    # refuses date submissions and keeps Goal Evidence freshness unknown.
    kb_business_date_review_v1: bool = False
    # Reviewed document topics are sealed to the same active KB Release;
    # off keeps ordinary subject attribution unknown.
    kb_document_topics_v1: bool = False
    kb_topic_send_confirmation_v1: bool = False
    # Full active-Release document catalog through the existing Goal executor.
    # Requires reviewed topics for subject filtering; off removes this tool.
    kb_document_catalog_goal_v1: bool = False
    # Exact active KB revision bytes for complete TXT/Markdown Goal summaries;
    # Also derives exact request-only documents from verified KB QUERY authority;
    # off removes derivation and the tool. Evidence still requires reviewed dates.
    kb_document_full_text_goal_v1: bool = False
    # AN-05 publishes a framework-neutral AnalysisDirective from governed
    # RoutePlan semantics. It never reads Evidence or changes Legacy delivery;
    # off removes the adjacent Routing artifact and keeps the AN-04 fallback.
    analysis_directive_v1: bool = False
    # D3 projects sealed Analysis v2 artifacts through Delivery into a
    # payload-free AnswerView summary. It serves the document Primary runtime
    # and never accesses a source directly.
    delivery_view_model_v1: bool = False
    # Typed, Claim/Citation/Evidence-bound prose for report artifacts. It only
    # projects an already closed Delivery Answer View; off preserves the prior
    # flat narrative snapshot and all existing report export behavior.
    governed_report_narratives_v1: bool = False
    # D5 publishes the governed AnswerView on the canonical chat SSE and
    # persists the same model for hydration. Off retains the complete legacy
    # text/table/citation path.
    delivery_view_sse_v1: bool = False
    # Delivery-only item streaming of verified views; off retains one final view.
    delivery_incremental_sse_v1: bool = False
    # Delivery-only reuse of an actor-owned completed AnswerView for a
    # presentation follow-up; it skips Routing/Execution/Evidence/Analysis
    # and remains off until source revalidation and full history consumers are
    # accepted.
    presentation_delivery_reuse_v1: bool = False
    verified_section_sse_v1: bool = False
    # First-batch document RAG Primary cutover. It reuses one authorized
    # retrieval result, then requires governed Evidence, Analysis and Delivery
    # before user-visible output. It does not depend on Shadow comparison or
    # structured SSE. Off makes document delivery fail closed instead of
    # restoring the retired legacy document-answer path. Independent DB,
    # business, hybrid and report capabilities keep their own feature gates.
    document_rag_primary_v1: bool = False
    # Evidence-bound knowledge synthesis through the existing Analysis ports.
    # Off retains the deterministic excerpt strategy and the same data controls.
    knowledge_semantic_analysis_v1: bool = False
    # Registered DB records execute with a pinned grant and enter formal
    # Evidence/Analysis/Delivery; no raw DB answer is published by this path.
    governed_record_lookup_v1: bool = False
    # One governed DAG combines an exact registered order lookup and selected
    # knowledge retrieval, followed by one Evidence/Analysis/Delivery result.
    governed_knowledge_record_composite_v1: bool = False
    ui: bool = False
    # Read-only, database-backed knowledge-base operations snapshot. It never
    # grants retrieval scope or mutates an index; off makes the console fail
    # closed instead of falling back to demonstration data.
    kb_runtime_console: bool = False
    kb_retrieval_preview_v1: bool = False
    kb_retrieval_preview_hybrid_v1: bool = False
    # P1 fixed built-in E0 Skill Catalog management read. It exposes only
    # code-published safe metadata through an existing runtime-read boundary;
    # off removes this surface and never affects authorization or execution.
    skill_catalog_v1: bool = False
    # Managed versions/publication/grants; disabled hides all managed catalog mutations.
    managed_skills_v1: bool = False
    office_trial_acceptance_v1: bool = False
    office_natural_language_plan_v1: bool = False
    managed_instruction_skills_v1: bool = False
    # Explicit Office tasks only; requires a pinned networkless worker and current source/model grants.
    office_skill_execution_v1: bool = False
    # Approved table plans only; source/model grants and byte verification remain mandatory.
    office_table_processing_v1: bool = False
    office_workbook_copy_v1: bool = False
    office_structured_meeting_v1: bool = False
    # Read-only, session-authorized chat prompt shortcuts. Off removes the menu
    # endpoint; neither state changes routing priority or execution authority.
    chat_skill_shortcuts_v1: bool = False
    # Reviewed external package ingress; never installs or executes package code.
    skill_package_ingress_v1: bool = False
    # Fixed AIHOT read adapter; requires current source and network authorization.
    aihot_read_v1: bool = False
    # P2 fixed-pin E0 plan compilation. It accepts only one reviewed built-in
    # Skill pin and still requires existing ScopeGrant and PlanValidator gates;
    # off rejects compilation before any plan, Tool, or data access is created.
    skill_fixed_e0_compilation_v1: bool = False
    # Passive model-proposal observation for Skill selection. It validates a
    # safe candidate against the exact authorized snapshot, records only safe
    # hashes/decisions/reasons, and cannot alter Primary or invoke a Tool.
    skill_resolver_shadow_v1: bool = False
    # P3 ExecutionBatch-first fixed E0 primary. It can run only the P2-bound
    # plan through the existing PlanExecutor once, then consumes its sealed
    # batch through Evidence/Analysis/Delivery; off preserves the prior path.
    skill_fixed_e0_primary_v1: bool = False
    # Cockpit exposure for the fixed E0 primary. It requires one authorized
    # knowledge source/KB and reuses the canonical chat SSE Delivery projection;
    # off keeps the existing document chat route and invokes no fixed-E0 plan.
    skill_fixed_e0_chat_primary_v1: bool = False
    # Bind the selected 1–3 KBs, pinned releases and current access checks to
    # the existing knowledge Skill plan. Off restores the fixed single-KB path.
    skill_knowledge_selected_scope_v1: bool = False
    # Compile one request-level node for selected multi-KB knowledge questions.
    # Requires the governed selected scope; off retains the old per-KB nodes.
    skill_multi_kb_retrieval_v1: bool = False
    # P3 read-only TaskProgress projection. It reads sealed AgentRun facts only
    # and cannot schedule work, resume a run, or expose Tool payloads.
    task_progress_view_v1: bool = False
    # Request-local macro adapter for the existing fixed E0 cockpit. Tools and
    # authorization stay in the current executor; off selects Current runtime.
    execution_langgraph_v1: bool = False
    # Negotiated, payload-free execution progress on the existing chat stream.
    execution_progress_sse_v1: bool = False
    report_pdf: bool = False

    @model_validator(mode="after")
    def validate_resource_authorization_runtime_mode(self) -> "FeatureFlags":
        """Reject contradictory authorization and external E0 deployments."""
        if self.material_lookup_v1 and not (
            self.query_envelope_v1
            and self.route_plan_v1
            and self.shared_context_tool
            and self.conversation_memory_actions
            and self.authorized_scope_grant
            and self.resource_authorization_v2
            and self.resource_authorization_runtime_mode == "enforce"
        ):
            raise ValueError(
                "material lookup requires the governed query envelope, routing and enforced resource grants"
            )
        if self.sales_publication_refresh_v1 and not (
            self.sales_provider_v1 and self.controlled_data_api_v1
        ):
            raise ValueError(
                "sales publication refresh requires the sales provider and controlled data API"
            )
        if self.sales_provider_v1 and not (
            self.sales_logistics_analytics_v1
            and self.data_query_rule_access_v1
            and self.enterprise_resource_authorization_v1
            and self.authorized_scope_grant
        ):
            raise ValueError(
                "sales provider requires governed sales, source/rule authorization and scope grants"
            )
        if self.aihot_read_v1 and not (
            self.skill_package_ingress_v1
            and self.authorized_scope_grant
            and self.resource_authorization_v2
            and self.resource_authorization_runtime_mode == "enforce"
            and self.network_modes_v1
            and self.model_access_v1
            and self.web_search_v1
        ):
            raise ValueError(
                "FF_V2_AIHOT_READ_V1 requires skill ingress, current enforced scope and network/model control"
            )
        if self.enterprise_resource_authorization_v1 and (
            not self.resource_authorization_v2
            or self.resource_authorization_runtime_mode != "enforce"
        ):
            raise ValueError(
                "FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1 requires "
                "FF_V2_RESOURCE_AUTHORIZATION_V2 and enforce mode"
            )
        if self.global_kb_rerank_v1 and not self.authorized_resource_routing:
            raise ValueError("FF_V2_GLOBAL_KB_RERANK_V1 requires FF_V2_AUTHORIZED_RESOURCE_ROUTING")
        if self.knowledge_semantic_analysis_v1 and not (
            self.document_rag_primary_v1 and self.analysis_directive_v1
        ):
            raise ValueError(
                "FF_V2_KNOWLEDGE_SEMANTIC_ANALYSIS_V1 requires "
                "FF_V2_DOCUMENT_RAG_PRIMARY_V1 and FF_V2_ANALYSIS_DIRECTIVE_V1"
            )
        if self.governed_record_lookup_v1:
            missing = tuple(
                name
                for name, enabled in (
                    (
                        "enterprise_resource_authorization_v1",
                        self.enterprise_resource_authorization_v1,
                    ),
                    ("query_envelope_v1", self.query_envelope_v1),
                    ("route_plan_v1", self.route_plan_v1),
                    ("analysis_directive_v1", self.analysis_directive_v1),
                    ("delivery_view_model_v1", self.delivery_view_model_v1),
                )
                if not enabled
            )
            if missing:
                raise ValueError("FF_V2_GOVERNED_RECORD_LOOKUP_V1 requires " + ",".join(missing))
        if self.governed_knowledge_record_composite_v1:
            missing = tuple(
                name
                for name, enabled in (
                    ("governed_record_lookup_v1", self.governed_record_lookup_v1),
                    ("knowledge_semantic_analysis_v1", self.knowledge_semantic_analysis_v1),
                    ("goal_execution_resolution_v1", self.goal_execution_resolution_v1),
                    ("authorized_resource_routing", self.authorized_resource_routing),
                    ("knowledge_base_snapshot_pinning", self.knowledge_base_snapshot_pinning),
                )
                if not enabled
            )
            if missing:
                raise ValueError(
                    "FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1 requires " + ",".join(missing)
                )
        if (
            self.resource_authorization_runtime_mode != "legacy"
            and not self.resource_authorization_v2
        ):
            raise ValueError(
                "FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE="
                f"{self.resource_authorization_runtime_mode} requires "
                "FF_V2_RESOURCE_AUTHORIZATION_V2=true"
            )
        if self.knowledge_base_read_view:
            missing = tuple(
                name
                for name, enabled in (
                    ("FF_V2_RESOURCE_AUTHORIZATION_V2", self.resource_authorization_v2),
                    (
                        "FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE",
                        self.knowledge_base_release_pipeline,
                    ),
                )
                if not enabled
            )
            if missing:
                raise ValueError(
                    "FF_V2_KNOWLEDGE_BASE_READ_VIEW=true requires " + ",".join(missing)
                )
        if self.platform_manager_all_published_kb_read:
            missing = tuple(
                name
                for name, enabled in (
                    ("FF_V2_KNOWLEDGE_BASE_READ_VIEW", self.knowledge_base_read_view),
                    ("FF_V2_RESOURCE_AUTHORIZATION_V2", self.resource_authorization_v2),
                    (
                        "FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE",
                        self.knowledge_base_release_pipeline,
                    ),
                )
                if not enabled
            )
            if missing:
                raise ValueError(
                    "FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ=true requires "
                    + ",".join(missing)
                )
        if self.skill_knowledge_selected_scope_v1 and not self.skill_fixed_e0_chat_primary_v1:
            raise ValueError(
                "FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1 requires FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1"
            )
        if self.skill_multi_kb_retrieval_v1:
            missing = tuple(
                name
                for name, enabled in (
                    (
                        "FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1",
                        self.skill_knowledge_selected_scope_v1,
                    ),
                    ("FF_V2_AUTHORIZED_SCOPE_GRANT", self.authorized_scope_grant),
                    ("FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING", self.knowledge_base_snapshot_pinning),
                )
                if not enabled
            )
            if missing:
                raise ValueError("FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1 requires " + ",".join(missing))
        if self.skill_fixed_e0_chat_primary_v1:
            missing = tuple(
                name
                for name, enabled in (
                    ("FF_V2_QUERY_ENVELOPE_V1", self.query_envelope_v1),
                    ("FF_V2_ROUTE_PLAN_V1", self.route_plan_v1),
                    ("FF_V2_ANALYSIS_DIRECTIVE_V1", self.analysis_directive_v1),
                    ("FF_V2_AUTHORIZED_RESOURCE_ROUTING", self.authorized_resource_routing),
                    ("FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING", self.knowledge_base_snapshot_pinning),
                    ("FF_V2_DELIVERY_VIEW_MODEL_V1", self.delivery_view_model_v1),
                    ("FF_V2_DELIVERY_VIEW_SSE_V1", self.delivery_view_sse_v1),
                    ("FF_V2_SKILL_CATALOG_V1", self.skill_catalog_v1),
                    ("FF_V2_SKILL_FIXED_E0_COMPILATION_V1", self.skill_fixed_e0_compilation_v1),
                    ("FF_V2_SKILL_FIXED_E0_PRIMARY_V1", self.skill_fixed_e0_primary_v1),
                )
                if not enabled
            )
            if missing:
                raise ValueError(
                    "FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=true requires " + ",".join(missing)
                )
        if self.execution_langgraph_v1 and not self.skill_fixed_e0_chat_primary_v1:
            raise ValueError("FF_V2_EXECUTION_LANGGRAPH_V1 requires fixed E0 chat primary")
        if self.execution_progress_sse_v1 and not (
            self.skill_fixed_e0_chat_primary_v1
            or self.chat_attachment_full_text_analysis_v1
            or self.chat_attachment_targeted_retrieval_v1
            or self.sales_logistics_analytics_v1
        ):
            raise ValueError("FF_V2_EXECUTION_PROGRESS_SSE_V1 requires a governed chat primary")
        if self.multi_goal_route_entry_v1:
            missing = [
                name
                for name in (
                    "query_envelope_v1",
                    "goal_routing_v1",
                    "authorized_scope_grant",
                    "route_plan_v1",
                    "pending_route_state",
                    "knowledge_base_snapshot_pinning",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError("FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1 requires " + ",".join(missing))
        if self.goal_execution_resolution_v1:
            missing = [
                name
                for name in (
                    "query_envelope_v1",
                    "goal_routing_v1",
                    "authorized_scope_grant",
                    "route_plan_v1",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError("FF_V2_GOAL_EXECUTION_RESOLUTION_V1 requires " + ",".join(missing))
        if self.multi_goal_execution_v1 and not (
            self.multi_goal_route_entry_v1 and self.goal_execution_resolution_v1
        ):
            raise ValueError(
                "FF_V2_MULTI_GOAL_EXECUTION_V1 requires multi_goal_route_entry_v1 "
                "and goal_execution_resolution_v1"
            )
        if self.bounded_supervisor_v1 and not (
            self.bounded_chat_agent_v1
            and self.multi_goal_execution_v1
            and self.knowledge_semantic_analysis_v1
        ):
            raise ValueError(
                "FF_V2_BOUNDED_SUPERVISOR_V1 requires bounded_chat_agent_v1, "
                "multi_goal_execution_v1 and knowledge_semantic_analysis_v1"
            )
        if self.supervisor_report_specialist_v1 and not (
            self.bounded_supervisor_v1 and self.governed_standard_reports_v1
        ):
            raise ValueError(
                "FF_V2_SUPERVISOR_REPORT_SPECIALIST_V1 requires bounded_supervisor_v1 and governed_standard_reports_v1"
            )
        if self.bounded_goal_selection_v1 and not (
            self.bounded_chat_agent_v1
            and self.multi_goal_execution_v1
            and self.knowledge_semantic_analysis_v1
        ):
            raise ValueError(
                "FF_V2_BOUNDED_GOAL_SELECTION_V1 requires bounded_chat_agent_v1, "
                "multi_goal_execution_v1 and knowledge_semantic_analysis_v1"
            )
        if self.goal_execution_feedback_v1 and not self.multi_goal_execution_v1:
            raise ValueError("FF_V2_GOAL_EXECUTION_FEEDBACK_V1 requires multi_goal_execution_v1")
        if self.goal_execution_adaptive_recovery_v1 and not self.goal_execution_feedback_v1:
            raise ValueError(
                "FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1 requires goal_execution_feedback_v1"
            )
        if self.goal_result_binding_v1 and not (
            self.goal_execution_feedback_v1 and self.kb_document_catalog_goal_v1
        ):
            raise ValueError(
                "FF_V2_GOAL_RESULT_BINDING_V1 requires goal_execution_feedback_v1 and kb_document_catalog_goal_v1"
            )
        if self.goal_analysis_quality_v1 and not self.knowledge_semantic_analysis_v1:
            raise ValueError(
                "FF_V2_GOAL_ANALYSIS_QUALITY_V1 requires knowledge_semantic_analysis_v1"
            )
        if self.goal_document_synthesis_v1 and not (
            self.goal_analysis_quality_v1 and self.kb_document_full_text_goal_v1
        ):
            raise ValueError(
                "FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1 requires goal_analysis_quality_v1 and kb_document_full_text_goal_v1"
            )
        if self.kb_document_binary_full_text_v1 and not self.kb_document_full_text_goal_v1:
            raise ValueError(
                "FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1 requires kb_document_full_text_goal_v1"
            )
        if self.goal_fact_partial_delivery_v1 and not self.subject_clarification_v1:
            raise ValueError(
                "FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1 requires FF_V2_SUBJECT_CLARIFICATION_V1"
            )
        if self.subject_clarification_v1:
            missing = [
                name
                for name in (
                    "multi_goal_execution_v1",
                    "pending_route_state",
                    "knowledge_content_topic_match_v1",
                    "knowledge_semantic_analysis_v1",
                )
                if not getattr(self, name)
            ]
            if missing:
                raise ValueError("FF_V2_SUBJECT_CLARIFICATION_V1 requires " + ",".join(missing))
        if self.kb_business_date_review_v1 and not self.knowledge_base_release_pipeline:
            raise ValueError(
                "FF_V2_KB_BUSINESS_DATE_REVIEW_V1 requires knowledge_base_release_pipeline"
            )
        if self.multi_goal_report_delivery_v1 and not self.multi_goal_execution_v1:
            raise ValueError("FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1 requires multi_goal_execution_v1")
        if self.multi_goal_report_artifact_v1 and not (
            self.multi_goal_execution_v1 and self.multi_goal_report_delivery_v1
        ):
            raise ValueError(
                "FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1 requires multi_goal_execution_v1 "
                "and multi_goal_report_delivery_v1"
            )
        if self.multi_goal_order_lookup_v1 and not (
            self.multi_goal_execution_v1 and self.governed_record_lookup_v1
        ):
            raise ValueError(
                "FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1 requires multi_goal_execution_v1 "
                "and governed_record_lookup_v1"
            )
        if self.governed_order_range_lookup_v1 and not (
            self.multi_goal_order_lookup_v1
            and self.record_range_lookup_v1
            and self.enterprise_resource_authorization_v1
        ):
            raise ValueError(
                "FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1 requires order lookup, range slots and enterprise authorization"
            )
        if self.kb_document_topics_v1 and not self.knowledge_base_release_pipeline:
            raise ValueError("FF_V2_KB_DOCUMENT_TOPICS_V1 requires knowledge_base_release_pipeline")
        if self.kb_topic_send_confirmation_v1 and not self.kb_document_topics_v1:
            raise ValueError("FF_V2_KB_TOPIC_SEND_CONFIRMATION_V1 requires kb_document_topics_v1")
        if self.kb_document_catalog_goal_v1 and not (
            self.multi_goal_execution_v1 and self.kb_document_topics_v1
        ):
            raise ValueError(
                "FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1 requires multi_goal_execution_v1 "
                "and kb_document_topics_v1"
            )
        if self.kb_document_full_text_goal_v1 and not (
            self.multi_goal_execution_v1 and self.kb_business_date_review_v1
        ):
            raise ValueError(
                "FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1 requires multi_goal_execution_v1 "
                "and kb_business_date_review_v1"
            )
        if self.governed_standard_reports_v1:
            missing = tuple(
                name
                for name, enabled in (
                    ("FF_V2_QUERY_ENVELOPE_V1", self.query_envelope_v1),
                    ("FF_V2_GOAL_ROUTING_V1", self.goal_routing_v1),
                    ("FF_V2_AUTHORIZED_SCOPE_GRANT", self.authorized_scope_grant),
                    ("FF_V2_ROUTE_PLAN_V1", self.route_plan_v1),
                    (
                        "FF_V2_SALES_LOGISTICS_ANALYTICS_V1",
                        self.sales_logistics_analytics_v1,
                    ),
                    ("FF_V2_DELIVERY_VIEW_MODEL_V1", self.delivery_view_model_v1),
                )
                if not enabled
            )
            if missing:
                raise ValueError(
                    "FF_V2_GOVERNED_STANDARD_REPORTS_V1=true requires " + ",".join(missing)
                )
        if self.verified_section_sse_v1 and not (
            self.execution_progress_sse_v1 and self.delivery_view_sse_v1
        ):
            raise ValueError(
                "FF_V2_VERIFIED_SECTION_SSE_V1 requires execution progress and delivery view SSE"
            )
        if self.delivery_incremental_sse_v1 and not self.delivery_view_sse_v1:
            raise ValueError(
                "FF_V2_DELIVERY_INCREMENTAL_SSE_V1 requires FF_V2_DELIVERY_VIEW_SSE_V1"
            )
        if self.sales_report_interaction_v1 and not (
            self.governed_standard_reports_v1
            and self.execution_progress_sse_v1
            and self.delivery_view_sse_v1
        ):
            raise ValueError(
                "FF_V2_SALES_REPORT_INTERACTION_V1 requires governed_standard_reports_v1, execution_progress_sse_v1 and delivery_view_sse_v1"
            )
        if self.governed_report_schedules_v1 and not self.governed_standard_reports_v1:
            raise ValueError(
                "FF_V2_GOVERNED_REPORT_SCHEDULES_V1=true requires "
                "FF_V2_GOVERNED_STANDARD_REPORTS_V1=true"
            )
        if self.governed_logistics_reports_v1 and not (
            self.governed_standard_reports_v1 and self.sales_logistics_analytics_v1
        ):
            raise ValueError(
                "FF_V2_GOVERNED_LOGISTICS_REPORTS_V1=true requires "
                "FF_V2_GOVERNED_STANDARD_REPORTS_V1=true and "
                "FF_V2_SALES_LOGISTICS_ANALYTICS_V1=true"
            )
        if self.data_query_rule_access_v1 and not self.enterprise_resource_authorization_v1:
            raise ValueError(
                "FF_V2_DATA_QUERY_RULE_ACCESS_V1 requires enterprise resource authorization"
            )
        if self.controlled_data_api_v1 and not (
            self.data_query_rule_access_v1
            and self.sales_logistics_analytics_v1
            and self.query_envelope_v1
            and self.route_plan_v1
            and self.authorized_scope_grant
            and self.analysis_directive_v1
            and self.delivery_view_model_v1
            and self.resource_authorization_runtime_mode == "enforce"
        ):
            raise ValueError(
                "FF_V2_CONTROLLED_DATA_API_V1 requires rule access, LF analytics, QueryEnvelope, RoutePlan, ScopeGrant, Analysis, Delivery and enforce authorization"
            )
        if self.period_data_snapshots_v1 and not self.controlled_data_api_v1:
            raise ValueError("FF_V2_PERIOD_DATA_SNAPSHOTS_V1 requires controlled data API")
        if self.controlled_logistics_data_v1 and not self.controlled_data_api_v1:
            raise ValueError("FF_V2_CONTROLLED_LOGISTICS_DATA_V1 requires controlled data API")
        if self.lf_order_shipment_detail_v1 and not (
            self.controlled_logistics_data_v1 and self.goal_result_binding_v1
        ):
            raise ValueError(
                "FF_V2_LF_ORDER_SHIPMENT_DETAIL_V1 requires controlled logistics data and Goal result binding"
            )
        if self.lf_order_grade_detail_v1 and not (
            self.lf_order_shipment_detail_v1
            and self.multi_goal_route_entry_v1
            and self.server_session_memory
        ):
            raise ValueError(
                "FF_V2_LF_ORDER_GRADE_DETAIL_V1 requires LF detail, multi-Goal routing and owned server memory"
            )
        if self.product_linkage_v1 and not (
            self.lf_order_grade_detail_v1 and self.goal_result_binding_v1
        ):
            raise ValueError("FF_V2_PRODUCT_LINKAGE_V1 requires LF grade and Goal result binding")
        if self.attachment_shipment_continuation_v1 and not (
            self.lf_order_shipment_detail_v1
            and self.chat_attachment_full_text_analysis_v1
            and self.multi_goal_route_entry_v1
            and self.pending_route_state
        ):
            raise ValueError(
                "FF_V2_ATTACHMENT_SHIPMENT_CONTINUATION_V1 requires detail, native attachment and route clarification"
            )
        if self.sales_bi_summary_v1 and not self.controlled_data_api_v1:
            raise ValueError("FF_V2_SALES_BI_SUMMARY_V1 requires controlled data API")
        if self.analysis_delivery_composition_v1 and not (
            self.sales_bi_summary_v1 and self.delivery_view_model_v1
        ):
            raise ValueError(
                "FF_V2_ANALYSIS_DELIVERY_COMPOSITION_V1 requires monthly summary and DeliveryView"
            )
        if self.analytics_explanation_v1 and not (
            self.sales_bi_summary_v1 and self.network_modes_v1 and self.model_access_v1
        ):
            raise ValueError(
                "FF_V2_ANALYTICS_EXPLANATION_V1 requires monthly summary and network modes with published model access"
            )
        if self.analytics_summary_egress_v1 and not self.analytics_explanation_v1:
            raise ValueError(
                "FF_V2_ANALYTICS_SUMMARY_EGRESS_V1 requires verified analytics explanation"
            )
        if self.business_planning_inputs_v1 and not self.dynamic_analysis_execution_v1:
            raise ValueError("business planning inputs requires dynamic_analysis_execution_v1")
        if self.dynamic_analysis_execution_v1 and not (
            self.model_access_v1 and self.network_modes_v1
        ):
            raise ValueError(
                "FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1 requires published model access and network modes"
            )
        return self


class Settings(BaseSettings):
    material_provider_config: Path | None = None
    sales_provider_config: Path | None = None
    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    app_env: str = "dev"
    api_host: str = "127.0.0.1"
    api_port: int = 5100
    api_key: str = "change_me"
    mcp_readonly_api_key: SecretStr = SecretStr("")
    # Local MCP upload source boundary; relative paths resolve from the repository.
    mcp_upload_root: Path = _REPO_ROOT / "data" / "raw_documents"
    foreign_trade_data_root: Path | None = None
    period_provider_url: str = ""
    period_provider_ca: Path | None = None
    period_provider_cert: Path | None = None
    period_provider_signing_key: Path | None = None
    period_provider_key: Path | None = None
    period_provider_binding: str = ""
    admin_role: str = "admin"
    auth_cookie_name: str = "v2_session"
    auth_cookie_secure: bool = False
    auth_session_ttl_seconds: int = 12 * 60 * 60
    auth_max_login_attempts: int = 5
    auth_lockout_seconds: int = 15 * 60
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    # Chat transport mode:
    # auto = honor request.stream; stream = force SSE; non_stream = force JSON.
    chat_response_mode: str = "auto"
    # Embedding: cloud Zhipu/GLM primary + local ST fallback. The env names are
    # reused verbatim from V1 (EMBEDDING_API_KEY / LOCAL_EMBEDDING_PATH) so an
    # existing V1 .env binds directly — see config/embedding.yaml in the V1 repo.
    embedding_zhipu_api_key: str = Field(
        "", validation_alias=AliasChoices("EMBEDDING_API_KEY", "EMBEDDING_ZHIPU_API_KEY")
    )
    embedding_zhipu_model: str = Field(
        "embedding-3", validation_alias=AliasChoices("EMBEDDING_MODEL", "EMBEDDING_ZHIPU_MODEL")
    )
    embedding_zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4/embeddings"
    embedding_timeout_seconds: int = 60
    embedding_batch_size: int = 16
    embedding_local_model_name: str = Field(
        "", validation_alias=AliasChoices("LOCAL_EMBEDDING_PATH", "EMBEDDING_LOCAL_MODEL_NAME")
    )
    embedding_local_device: str = "cpu"
    embedding_local_files_only: bool = True
    embedding_normalize: bool = True
    # Markdown ingestion budget. These values are inert unless the structural
    # Markdown feature flag is enabled.
    markdown_chunk_target_chars: int = Field(default=800, ge=200, le=4_000)
    markdown_chunk_overlap_chars: int = Field(default=80, ge=0, le=1_000)
    # App-state persistence (registry / review queue / table facts). Default
    # in-memory keeps tests fast; set persistence_backend=sqlite in .env for a
    # durable store that survives restarts.
    persistence_backend: str = "memory"
    database_url: str = f"sqlite:///{(_REPO_ROOT / 'data' / 'app.db').as_posix()}"
    # Canonical single-organization subject used by knowledge-base QUERY
    # grants. It is server-owned and is never accepted from an API payload.
    canonical_organization_id: str = "organization-default"
    office_agent_image: str = "enterprise-rag-dsh:0.2.1rc2"
    office_artifact_root: Path = _REPO_ROOT / "data" / "office_artifacts"
    model_access_encryption_key: SecretStr = Field(default=SecretStr(""), exclude=True)
    model_access_encryption_key_id: str = "model-access-key-v1"
    model_access_destinations: tuple[DestinationPolicy, ...] = Field(default=(), max_length=64)
    attachment_model_preauth_rules: tuple[AttachmentModelPreauthorizationRuleV1, ...] = Field(
        default=(), max_length=100
    )
    # QR-03 is inert unless the feature flag is also enabled. Shadow compares
    # safe projections while keeping client history authoritative; primary
    # makes the owned server session the only context source and writer.
    server_session_memory_mode: Literal["disabled", "shadow", "primary"] = "disabled"
    session_memory_max_turns: int = Field(default=40, ge=2, le=500)
    session_memory_max_tokens: int = Field(default=4000, ge=128, le=128_000)
    session_memory_turn_lease_seconds: int = Field(default=300, ge=30, le=3600)
    # QR-09 bounded clarification. The feature flag is the runtime gate; these
    # values are inert when it is disabled.
    pending_route_max_attempts: int = Field(default=3, ge=1, le=5)
    pending_route_ttl_seconds: int = Field(default=600, ge=30, le=86_400)
    # QR-05 encrypted replay lifetime. The encryption key intentionally is not
    # a Settings field so settings dumps/health responses cannot disclose it.
    replay_retention_days: int = Field(default=7, ge=1, le=365)
    replay_encryption_key: SecretStr = Field(default=SecretStr(""), exclude=True)
    # P4-A observability is append-only JSONL and stays off unless
    # FF_V2_OBSERVABILITY=true. The directory contains no secrets or raw DB slot
    # values; records are sanitized before writing.
    observability_log_dir: str = (_REPO_ROOT / "logs" / "query_log").as_posix()
    observability_retention_days: int = 30
    # Server-owned evaluation window, inert unless the private-record flag is on.
    # P3-3: release manifests (scripts/release/snapshot.py writes here; GET
    # /api/admin/releases only ever reads). No secrets — hashes only.
    release_manifest_dir: str = (_REPO_ROOT / "data" / "releases").as_posix()
    # P6: config-driven prompt label recorded in release manifests. There is
    # no real prompt-versioning system yet (out of scope until one exists);
    # the owner bumps this string when prompts change materially.
    prompt_version: str = "unversioned"
    # TM-3 advanced PDF (heavy deps, off by default — text-first + the needs_ocr
    # terminal state stay the default). Set a provider AND install the matching
    # optional extra to enable: ocr_provider=rapidocr (pip install -e .[ocr]),
    # pdf_table_provider=pymupdf uses the core dependency; pdfplumber needs
    # pip install -e .[pdf_tables]. Empty = off.
    ocr_provider: str = ""
    pdf_table_provider: str = ""
    ocr_lang: str = "ch"
    ocr_api_key: SecretStr = Field(
        default=SecretStr(""),
        exclude=True,
        validation_alias=AliasChoices("OCR_API_KEY", "GLM_OCR_API_KEY"),
    )
    ocr_model: str = "glm-ocr"
    ocr_base_url: str = "https://open.bigmodel.cn/api/paas/v4/layout_parsing"
    ocr_timeout_seconds: int = Field(default=120, ge=1, le=600)
    ocr_max_file_size_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=1 * 1024 * 1024,
        le=100 * 1024 * 1024,
    )
    # R4 formal PDF export. Browser binaries are provisioned explicitly by
    # deployment tooling; application startup never downloads Chromium.
    report_pdf_timeout_seconds: float = 45.0
    report_pdf_max_concurrency: int = 2
    report_pdf_max_detail_rows: int = 10_000
    report_pdf_max_file_size_bytes: int = 25 * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def normalized_chat_response_mode(self) -> str:
        value = self.chat_response_mode.strip().lower().replace("-", "_")
        if value in {"", "auto", "client", "request"}:
            return "auto"
        if value in {"stream", "streaming", "sse", "true", "1", "on"}:
            return "stream"
        if value in {"non_stream", "nonstream", "json", "false", "0", "off"}:
            return "non_stream"
        raise ValueError("CHAT_RESPONSE_MODE must be auto, stream, or non_stream")

    @cached_property
    def flags(self) -> FeatureFlags:
        return FeatureFlags()


@lru_cache
def get_settings() -> Settings:
    return Settings()
