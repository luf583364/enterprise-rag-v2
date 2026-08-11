# Report Skill Incubation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a manually testable, five-layer-aligned enterprise reporting skill suite without runtime integration.

**Architecture:** Split the upstream cross-layer report workflow into three framework-neutral skills owned by Execution, Analysis, and Delivery. Keep all production data access, authorization, Evidence construction, Citation mapping, orchestration, and LangGraph integration outside this batch.

**Tech Stack:** Agent Skills (`SKILL.md`), YAML UI metadata, Markdown references, repository architecture contracts, Python skill validator.

---

### Task 1: Freeze the project-specific boundaries

**Files:**
- Create: `docs/plans/2026-08-11-report-skill-incubation-design.md`
- Create: `.planning/2026-08-11-report-skill-incubation/findings.md`

**Step 1:** Record five-layer ownership and the excluded runtime work.

**Step 2:** Verify that the design assigns one declared extension point to each skill.

### Task 2: Create the Execution planning skill

**Files:**
- Create: `.agents/skills/plan-report-requirements/SKILL.md`
- Create: `.agents/skills/plan-report-requirements/agents/openai.yaml`
- Create: `.agents/skills/plan-report-requirements/references/output-shape.md`

**Step 1:** Initialize the skill with `init_skill.py`.

**Step 2:** Replace placeholders with bounded report-requirements planning instructions.

**Step 3:** Validate the skill with `quick_validate.py`.

### Task 3: Adapt the Analysis skill

**Files:**
- Modify: `.agents/skills/consulting-analysis/SKILL.md`
- Create: `.agents/skills/consulting-analysis/agents/openai.yaml`
- Create: `.agents/skills/consulting-analysis/references/analysis-frameworks.md`
- Create: `.agents/skills/consulting-analysis/references/output-shape.md`

**Step 1:** Remove data collection, chart rendering, report formatting, and independent Citation creation.

**Step 2:** Preserve evidence traceability, consulting analysis frameworks, and explicit limitations.

**Step 3:** Validate the skill with `quick_validate.py`.

### Task 4: Create the Delivery skill

**Files:**
- Create: `.agents/skills/deliver-enterprise-report/SKILL.md`
- Create: `.agents/skills/deliver-enterprise-report/agents/openai.yaml`
- Create: `.agents/skills/deliver-enterprise-report/references/report-blocks.md`
- Create: `.agents/skills/deliver-enterprise-report/references/output-shape.md`

**Step 1:** Initialize the skill with `init_skill.py`.

**Step 2:** Define deterministic report composition and explicit degradation rules.

**Step 3:** Validate the skill with `quick_validate.py`.

### Task 5: Add capability validation cases

**Files:**
- Create: `docs/plans/2026-08-11-report-skill-validation-cases.md`

**Step 1:** Add positive trigger cases for all three layers.

**Step 2:** Add negative and boundary cases for ordinary lookup, unauthorized scope growth, insufficient evidence, Citation fabrication, and Delivery fact creation.

**Step 3:** Review the final diff and confirm that no runtime configuration, dependency, route, DTO, SSE, database, or frontend files changed.
