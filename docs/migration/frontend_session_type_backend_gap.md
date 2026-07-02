# Frontend Session Type Backend Gap

Date: 2026-07-02

## Context

The web UI now separates two business pages:

- `dialogue`: ordinary LLM-style conversation.
- `qa`: enterprise RAG / business data question answering.

## Backend gaps

1. The backend session contract does not currently expose a persisted `session_type`.
2. The web app only has `/api/chat`, which is the enterprise chat/RAG endpoint. There is no separate ordinary LLM dialogue endpoint.

## Current frontend handling

- The frontend marks sessions as `dialogue` or `qa` locally in `apps/web/src/stores/sessions.ts`.
- The two modules render separate session rails and never mix sessions visually.
- The ordinary `dialogue` page does not call `/api/chat`; it records a local backend-gap response until a plain LLM endpoint exists.
- The `qa` page continues to use the existing chat/SSE/RAG path and remains the only place where knowledge context, retrieval trace, and citations are shown.

## Required backend follow-up

Add persisted session typing and a dedicated ordinary dialogue API if the product needs real model responses in `dialogue` without knowledge-base or database routing.
