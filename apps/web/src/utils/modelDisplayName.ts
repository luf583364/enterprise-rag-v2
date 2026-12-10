// Display labels only; never change the model ID sent to a provider.
// https://docs.bigmodel.cn/cn/guide/start/model-overview
const glmNames: Record<string, string> = Object.fromEntries([
  "GLM-5.4", "GLM-5.3", "GLM-5.2", "GLM-5.1", "GLM-5", "GLM-5-Turbo",
  "GLM-4.7", "GLM-4.7-FlashX", "GLM-4.7-Flash", "GLM-4.6",
  "GLM-4.5", "GLM-4.5-Air", "GLM-4.5-AirX", "GLM-4.5-Flash",
  "GLM-4-Long", "GLM-4-FlashX-250414", "GLM-4-Flash-250414",
  "GLM-OCR", "Embedding-3",
].map(name => [name.toLowerCase(), name]));

export function modelDisplayName(model: { model_id: string; display_name?: string }, providerKey?: string | null): string {
  const name = model.display_name?.trim();
  if (name && name !== model.model_id) return name;
  return (providerKey === "glm" ? glmNames[model.model_id] : undefined) || name || model.model_id;
}

export function connectionDisplayName(connection: { display_name: string; provider_key: string }, providers: readonly { provider_key: string; display_name: string }[]): string {
  const name = connection.display_name.trim();
  // Legacy script writes lost Chinese characters; keep readable aliases and immutable history intact.
  if (name && !/\?{3,}|\uFFFD/.test(name)) return name;
  return providers.find(provider => provider.provider_key === connection.provider_key)?.display_name || connection.provider_key;
}
