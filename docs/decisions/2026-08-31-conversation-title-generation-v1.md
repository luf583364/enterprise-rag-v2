# Conversation Title Generation v1

## Status

Accepted for local verification on 2026-08-31.

## Problem

The dialogue UI previously copied the first 24 characters of the first user
message into the session title. File-analysis instructions and long questions
therefore appeared nearly verbatim in the session rail, making titles noisy and
hard to scan.

## Decision

Conversation titles are display metadata adjacent to the chat ingress, not a
second Query Routing or answer-generation chain. After the first question is
submitted, the frontend requests a bounded title suggestion from
`POST /api/sessions/{session_id}/title-suggestion` in parallel with the normal
chat turn. The endpoint:

1. requires a server-authenticated identity and validates ownership of the
   actor-scoped session before calling a model;
2. sends only the first question text (maximum 2,000 effective characters) to
   the existing small GLM configuration, never attachment bytes, retrieved
   evidence, prompts from later turns, or business data;
3. accepts only strict JSON containing one 2–18 character title;
4. falls back to a deterministic bounded title on provider failure or invalid
   output; and
5. returns a suggestion only. The existing session rename API remains the sole
   persistence path, and the frontend applies the suggestion only if the title
   has not changed while the model was running.

The chat request is never blocked by title generation. A manual rename always
wins over an in-flight automatic suggestion.

## Rollout and rollback

Runtime flag: `FF_V2_CONVERSATION_TITLE_GENERATION_V1`.

Prerequisites are `FF_V2_CHAT_API=true`,
`FF_V2_SERVER_SESSION_MEMORY=true`, SQLite persistence, authentication, and the
existing GLM configuration. The local verification profile enables the flag;
safe examples default it off. Turning the flag off and restarting the API makes
the suggestion route unavailable while preserving existing sessions, titles,
messages, chat behavior, and authorization controls.
