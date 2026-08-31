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
