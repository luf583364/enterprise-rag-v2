import type { CatalogEntryV1 } from "@shared/modelAccess";

// Display labels only; never change the model ID sent to a provider.
// https://docs.bigmodel.cn/cn/guide/start/model-overview
const glmNames: Record<string, string> = Object.fromEntries([
  "GLM-5.4", "GLM-5.3", "GLM-5.2", "GLM-5.1", "GLM-5", "GLM-5-Turbo",
  "GLM-4.7", "GLM-4.7-FlashX", "GLM-4.7-Flash", "GLM-4.6",
  "GLM-4.5", "GLM-4.5-Air", "GLM-4.5-AirX", "GLM-4.5-Flash",
  "GLM-4-Long", "GLM-4-FlashX-250414", "GLM-4-Flash-250414",
  "GLM-OCR", "Embedding-3",
].map(name => [name.toLowerCase(), name]));

const normalize = (value: string) => value.toLowerCase().replace(/[\s·_-]+/g, "");

function configuredName(model: { model_id: string; display_name?: string }, providerKey?: string | null) {
  const name = model.display_name?.trim();
  if (name && name !== model.model_id) return name;
  return (providerKey === "glm" ? glmNames[model.model_id] : undefined) || name || model.model_id;
}

export function modelDisplayName(
  model: { model_id: string; display_name?: string; recorded_version?: string | null },
  providerKey?: string | null,
  entry?: CatalogEntryV1,
): string {
  const name = model.display_name?.trim();
  const fallback = configuredName(model, providerKey);
  if (!entry || entry.model_id !== model.model_id || entry.provider_key !== providerKey
    || !entry.account_listed || entry.version_source === "reference") return fallback;

  const version = entry.model_version;
  const catalogName = configuredName(entry, providerKey);
  const previous = entry.previous_version || model.recorded_version;
  const followsCatalog = !name || name === model.model_id || name === entry.previous_display_name
    || normalize(name) === normalize(catalogName) || (previous && normalize(name) === normalize(previous));
  if (!version) return name === entry.previous_display_name || !name || name === model.model_id ? catalogName : fallback;

  // Legacy labels use spaces and a middle dot where the official name uses hyphens.
  const release = version.match(/^(.+)[- ·_](\d{4,8})$/);
  const saved = name?.match(/^(.+?)(\s*·\s*|[-_ ])(\d{4,8})$/);
  if (release && saved && normalize(saved[1]) === normalize(release[1])) {
    const updated = saved[1] + saved[2] + release[2];
    return updated.length <= 120 ? updated : version;
  }
  if (previous && name === `${catalogName} · ${previous}` && `${catalogName} · ${version}`.length <= 120)
    return `${catalogName} · ${version}`;
  if (!followsCatalog && !(release && name && normalize(name) === normalize(release[1]))) return fallback;
  if (release || normalize(version).startsWith(normalize(catalogName))) return version;
  if (normalize(catalogName).endsWith(normalize(version))) return catalogName;
  const combined = `${catalogName} · ${version}`;
  return combined.length <= 120 ? combined : catalogName;
}

export function catalogVersionLabel(entry: CatalogEntryV1): string {
  if (!entry.model_version) return "";
  if (entry.version_source === "reference") return `资料版本（${entry.reference_date}）· ${entry.model_version}`;
  return `${entry.version_source === "deepseek_official" ? "官方版本" : "接口版本"} · ${entry.model_version}`;
}

export function matchesCatalogModel(entry: CatalogEntryV1, query: string): boolean {
  const term = normalize(query);
  return [entry.model_id, entry.display_name, entry.model_version].some(value => value && normalize(value).includes(term));
}

export function connectionDisplayName(connection: { display_name: string; provider_key: string }, providers: readonly { provider_key: string; display_name: string }[]): string {
  const name = connection.display_name.trim();
  // Legacy script writes lost Chinese characters; keep readable aliases and immutable history intact.
  if (name && !/\?{3,}|\uFFFD/.test(name)) return name;
  return providers.find(provider => provider.provider_key === connection.provider_key)?.display_name || connection.provider_key;
}
