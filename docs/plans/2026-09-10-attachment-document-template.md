# Attachment document template Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按用户 2026-09-10 提供的模板交付结论、文件概览、分层核心发现、证明材料表格和按对象分组的建议，提示统一置后。

**Architecture:** 保留现有五层链。Analysis 内部以类型化记录集提出表格事实，整个表格与原始 Evidence 独立核验后才转成既有 VerifiedDataView；Delivery 负责章节顺序、列表、表格与建议分组。保留全部鉴权、事实核验和来源绑定，不新增 SSE 字段。

**Tech Stack:** Python/Pydantic、现有 Analysis/Delivery、Vue 3/TypeScript、Vitest、pytest。

用户已授权实施；在现有工作目录执行，不提交或覆盖其他未提交工作。仅定向测试，不做全量回归。案例模板的“旷工”不得取代原文“无出勤记录”。

## 1. 提示位置与现有规则

- 已修改 `apps/web/src/components/delivery/AnswerViewRenderer.vue`，附件 partial 提示移至正文后。
- 已验证 `AnswerViewRenderer.test.ts` 19 项及 8 个合成视觉场景。
- 本次现场请求 `245bf9ba-6d3f-48d5-af04-be10e639e16e` 已完成、partial，仅记录候选拒绝，无核验超时标记；没有保存逐条拒绝内容。规则位于 `attachment_semantic_entailment_verifier.py`、`claim_verifier_v2.py`，概述/建议前提绑定位于 `attachment_semantic_analysis_strategy.py`。

## 2. 类型化表格事实

- 新增 `apps/api/app/domain/agent_run/attachment_document_proposal.py`：有界记录集、候选表格绑定与 Analysis 内部策略返回协议。
- 修改 `attachment_semantic_analysis_strategy.py`：表格仍作为待核验事实，文本核验包含标题、列语义、完整行值；旧 propose 接口保留。
- 修改 `attachment_full_text_analysis.py`：仅从完全通过核验、证据闭合的表格候选生成 `VerifiedDataViewV1`。失败表格不得交付；不从前端自由文本推断表格。
- 新增定向用例：真实结构的五行三列表格完整保留；修改单元格或拒绝表格时不放行；无表格/关闭路径兼容。

## 3. Delivery 与页面

- 修改 `delivery_planner_v1.py`、`answer_view_projector_v1.py`，在“核心发现”相应位置展示已验证表格，保持章节与项目编号连续。
- 修改 `DeliveryNarrativeBlock.vue`、`DeliveryTableBlock.vue`、`AnswerViewRenderer.vue`：主题后展示子项列表；建议按对象展示有序步骤；末尾集中限制、状态与来源。保留安全转义和现有类型化表格。
- 不写死文件名、假期规则、表格行数或部门建议；使用用户案例验收结构。

## 4. 配置、验收与回滚

- 为新增结构化记录能力增加 `FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1`，typed 默认 false；根 `.env`/local YAML=true，example env/YAML=false；中文注释写明依赖、数据边界和关闭效果。
- 只运行相关 attachment Analysis/Delivery pytest、对应组件 Vitest、定向静态检查及桌面/手机视觉检查。
- 用户已授权将《考勤4.png》文本发至项目配置的 GLM，必要时继续真实附件复验；不写生产会话记录。模型拒绝或超时继续明确提示，不强制伪造完整结果。
- 更新操作指南和本计划的结果。关闭开关并重启恢复此前附件交付能力；不回退鉴权、证据核验或历史数据。

## 实施与验收结果（2026-09-10）

模板、类型化表格、连续编号、分组建议显示、提示后置及配置已落地；86 项后端和 38 项前端定向测试、相关静态检查、8 个合成视觉场景和 2 个真实输出视觉场景通过。未做全量回归。

真实 GLM 多次复验仍会省略或拒绝 HR 建议。最终真实候选及独立复核均为 partial：表格与四章节已交付，HR 组未通过，因此“真实模型稳定 1:1 复刻”没有标为完成。核验按整个候选组处理，不能为了完整版式把未通过的内容补回。

实现边界见 [ADR](../decisions/2026-09-10-attachment-document-template-v1.md)，结果与剩余问题见 [报告](../reports/2026-09-10-attachment-document-template.md)。本地开关 true，重启 API、刷新前端后生效；已有历史回答不自动重写。
