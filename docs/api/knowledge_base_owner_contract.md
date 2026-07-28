# Knowledge Base Owner Contract

## Rule

Every knowledge base created through an HTTP API is owned by the authenticated
principal that created it. Clients cannot submit or override ownership fields.

## Fields

- `owner_actor_id`: stable server-authenticated user or compatibility-principal ID.
- `owner_display_name`: display snapshot captured from the same trusted principal.

Both fields are returned by knowledge-base list, admin-management, and runtime
console projections. They are nullable only for knowledge bases created before
revision `20260725_0021`; the UI must label those records as historical ownership
data rather than inventing an owner.

Soft-deleting and recreating the same knowledge-base ID is treated as a new
creation and binds ownership to the new creator.
