import "server-only";

/**
 * Check a key before storing it, using each provider's model list: it costs nothing and
 * also tells us whether the chosen model is available to this key.
 */
type Check = { url: string; headers: (key: string) => Record<string, string>; ids: (body: unknown) => string[] | null };

const bearer = (key: string) => ({ Authorization: `Bearer ${key}` });
const dataIds = (body: unknown) => ((body as { data?: { id: string }[] }).data ?? []).map((m) => m.id);

const CHECKS: Record<string, Check> = {
  anthropic: {
    url: "https://api.anthropic.com/v1/models?limit=1000",
    headers: (key) => ({ "x-api-key": key, "anthropic-version": "2023-06-01" }),
    ids: dataIds,
  },
  openai: { url: "https://api.openai.com/v1/models", headers: bearer, ids: dataIds },
  gemini: {
    url: "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
    headers: (key) => ({ "x-goog-api-key": key }),
    ids: (body) => ((body as { models?: { name: string }[] }).models ?? []).map((m) => m.name.replace(/^models\//, "")),
  },
  groq: { url: "https://api.groq.com/openai/v1/models", headers: bearer, ids: dataIds },
  mistral: { url: "https://api.mistral.ai/v1/models", headers: bearer, ids: dataIds },
  deepseek: { url: "https://api.deepseek.com/models", headers: bearer, ids: dataIds },
  xai: { url: "https://api.x.ai/v1/models", headers: bearer, ids: dataIds },
  openrouter: { url: "https://openrouter.ai/api/v1/key", headers: bearer, ids: () => null },
  together_ai: {
    url: "https://api.together.xyz/v1/models",
    headers: bearer,
    ids: (body) => (Array.isArray(body) ? (body as { id: string }[]).map((m) => m.id) : null),
  },
  fireworks_ai: { url: "https://api.fireworks.ai/inference/v1/models", headers: bearer, ids: dataIds },
  cohere: {
    url: "https://api.cohere.com/v1/models?page_size=1000",
    headers: bearer,
    ids: (body) => ((body as { models?: { name: string }[] }).models ?? []).map((m) => m.name),
  },
};

// Model lists include embedding, speech, image and moderation models that can't review code.
const NOT_CHAT = /(embed|tts|whisper|dall-e|davinci|babbage|moderation|image|audio|realtime|transcri|search|rerank|speech|guard|vision-preview)/i;

export type ModelList = { ok: true; ids: string[] | null } | { ok: false; field: "apiKey"; message: string };

/** The models this key can use, or null when the provider doesn't list them. Costs nothing. */
export async function listModels(provider: string, apiKey: string): Promise<ModelList> {
  const check = CHECKS[provider];
  if (!check) return { ok: false, field: "apiKey", message: "That provider isn't supported." };
  let resp: Response;
  try {
    resp = await fetch(check.url, { headers: check.headers(apiKey), cache: "no-store", signal: AbortSignal.timeout(15_000) });
  } catch {
    return { ok: false, field: "apiKey", message: "Couldn't reach the provider to check the key. Try again in a moment." };
  }
  if (resp.status === 401 || resp.status === 403) {
    return { ok: false, field: "apiKey", message: "The provider rejected this key. Check that you copied all of it." };
  }
  if (!resp.ok) {
    return { ok: false, field: "apiKey", message: `The provider couldn't check the key right now (HTTP ${resp.status}). Try again.` };
  }
  const ids = check.ids(await resp.json().catch(() => ({})));
  return { ok: true, ids: ids && ids.length > 0 ? [...new Set(ids.filter((id) => !NOT_CHAT.test(id)))].sort() : null };
}

export type KeyCheck = { ok: true } | { ok: false; field: "apiKey" | "model"; message: string };

export async function checkKey(provider: string, model: string, apiKey: string): Promise<KeyCheck> {
  const models = await listModels(provider, apiKey);
  if (!models.ok) return models;
  if (models.ids && !models.ids.includes(model)) {
    return { ok: false, field: "model", message: `This key can't use ${model}. Check the model name in your provider's docs.` };
  }
  return { ok: true };
}
