import type { CreateEntityRequest, EntityAlias } from "@shared/entity-registry";

export const MAX_BATCH_ENTITY_NAMES = 200;

export function normalizeEntityNames(raw: string, limit = MAX_BATCH_ENTITY_NAMES): string[] {
  const seen = new Set<string>();
  const result: string[] = [];

  for (const line of raw.split(/\r?\n/)) {
    const value = line.split("\t", 1)[0]?.trim() ?? "";
    const key = value.toLocaleLowerCase("zh-CN");
    if (!value || seen.has(key)) continue;
    seen.add(key);
    result.push(value);
  }

  return result.slice(0, limit);
}

export function mergeEntityAliases(canonicalName: string, aliases: string[]): EntityAlias[] {
  const seen = new Set<string>();
  const result: EntityAlias[] = [];

  for (const candidate of [canonicalName, ...aliases]) {
    const value = candidate.trim();
    const key = value.toLocaleLowerCase("zh-CN");
    if (!value || seen.has(key)) continue;
    seen.add(key);
    result.push({ value });
  }

  return result;
}

export function newEntityId(uuid?: () => string, now = Date.now()): string {
  const value = uuid?.() ?? `${now.toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `entity-${value}`.slice(0, 80);
}

export function buildQuickEntityDraft(
  canonicalName: string,
  entityType: string,
  entityId: string,
): CreateEntityRequest {
  return {
    entity_id: entityId,
    canonical_name: canonicalName.trim(),
    entity_type: entityType.trim(),
    aliases: mergeEntityAliases(canonicalName, []),
    source_bindings: [],
    enabled: false,
  };
}
