// Frontend re-export of the canonical SSE contract.
// Canonical source: packages/shared-types/src/events.ts (via @shared alias).
// Do not redefine event shapes here — import them, so the contract stays single-source.
export type * from "@shared/events";
export type * from "@shared/chat";

// TableEvent.presentation is optional: absence keeps the legacy complete-table path.
