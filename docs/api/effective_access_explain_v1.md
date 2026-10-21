# Effective Access Explain API V1

`POST /api/admin/authorization/explain` requires an authenticated session with
`authorization.grant.read`.

```json
{"user_id":"...","resource_type":"KNOWLEDGE_BASE","resource_id":"...","action":"QUERY"}
```

The response is a read-only explanation of existing decisions, including
`runtime_mode`, `authorization_revision`, functional capability, memberships,
V1/V2 decisions, availability, sources, and stable reason codes. It is not
available through normal chat delivery and cannot be used as an execution
credential.

The same endpoint accepts `DATABASE_SOURCE` and `DATA_QUERY_RULE`. For a query
rule, `business.analytics.execute`, source authorization, rule authorization,
current definition, readiness and enabled state must all hold. The canonical
resource resolver remains the decision authority, including protected built-in
super-admin, direct user, department and organization grants and validity dates.

Rule explanations add nullable `data_query_rule` with `rule_id`, `source_id`,
`source_authorized`, `rule_authorized`, `enabled`, `ready`, `source_ready` and
`source_sources`. Top-level `resource_sources` describes the rule grants;
`source_sources` describes its source grants. Other resource types return null.
Stable reasons distinguish missing function/source/rule authority, expired or
revoked relationships, disabled rules, definition conflict and unavailable
sources. Inactive-grant diagnostics never confer access. Unknown rule IDs and
extra client control fields remain rejected.
