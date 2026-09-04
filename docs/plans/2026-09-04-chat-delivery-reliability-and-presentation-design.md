# Chat Delivery Reliability and Presentation Design

## Goal and confirmed constraints

Restore reliable ordinary chat and temporary-attachment analysis without
weakening authorization, evidence admission, or claim verification. Every
successful response must use one Delivery-owned reading order rather than
letting individual chat paths select unrelated renderers.

The owner-approved visual reference is the document-analysis reading flow:

1. conclusion or concise answer;
2. document overview when a document is the subject;
3. key findings, with fact/recommendation distinctions;
4. governed tables only when structured evidence exists;
5. actionable next steps;
6. limitations and citations, phrased for users rather than exposing internal
   reason codes.

Short social and factual replies use the same hierarchy at reduced density:
they must not manufacture a report, table, or unsupported recommendation.

## Runtime boundaries

Query Routing may recover a safe, authorized knowledge intent when semantic
classification is unavailable; it must not enlarge the user scope. Attachment
Execution, Evidence, and Analysis keep fail-closed policy for authorization,
ownership, provenance, and unsupported claims. A transient provider or
formatting failure must retain its typed diagnostic reason and offer only a
governed retry/degraded outcome, never a hidden preview-injection path.

Delivery receives only a verified/limited AnswerView and applies the same
renderer for temporary attachments, document retrieval, and governed data
answers. The frontend does not infer findings, create citations, or convert an
error into a successful answer.

## Presentation and accessibility specification

Reuse `AnswerViewRenderer` and its registered narrative, table, citation, and
resource blocks. Narrative blocks stay in one continuous reading surface:
section titles use the existing brand left rule, important labels use semantic
text emphasis, and tables keep their own keyboard-focusable horizontal scroller.
Attachment AnswerViews must no longer be diverted to raw Markdown.

The renderer must support ready, partial, refused, failed, loading, and empty
states. Partial results show a user-facing evidence notice; raw runtime codes
and provider identifiers never appear as the visible explanation. Existing
focus-visible tokens, reduced-motion handling, semantic headings, list markup,
and text contrast remain mandatory.

## Acceptance criteria

- A normal knowledge question in automatic workspace mode reaches an authorized
  execution path instead of a generic clarification solely because semantic
  classification was unavailable.
- A primary-memory submission either completes or leaves one explicit,
  retryable error state; it does not leave an unexplained user-only turn.
- Attachment failures record the nested safe reason codes at the request
  boundary, while no attachment text leaks into ordinary logs.
- Every AnswerView, including temporary attachments, uses `AnswerViewRenderer`.
- Document analysis visibly follows conclusion, overview/findings, table when
  supported, actions, limitations, and citations; short answers remain concise.
- Focused backend and frontend regression tests cover each repaired boundary.
