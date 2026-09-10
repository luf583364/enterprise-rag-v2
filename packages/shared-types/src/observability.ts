/** Server-bound account identity exposed only through audit-authorized APIs. */
export interface QueryActorIdentityV1 {
  actor_id: string | null;
  actor_username: string | null;
  actor_display_name: string | null;
  actor_department: string | null;
}

/** Persisted question and answer joined by exact session ownership and request ID. */
export interface QueryConversationV1 {
  question: string;
  answer: string;
}
