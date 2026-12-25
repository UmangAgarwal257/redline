/**
 * AI providers an account can bring its own key for. Matches KEY_ONLY_PROVIDERS in
 * agent/src/redline/installations.py: providers that sign in with the API key alone, so one
 * account can't make Redline use the server's own cloud credentials or reach its network.
 */
export type Provider = {
  id: string;
  label: string;
  keyHint: string;
  /** Suggested model names, best first; any model the provider offers works. */
  models: string[];
  docs: string;
};

/** What to say about a suggested model when choosing between them. */
export const MODEL_NOTES: Record<string, string> = {
  "anthropic/claude-sonnet-5-6": "Recommended. Caught 81% of real bugs in our tests. A small pull request costs 1 to 4 cents.",
  "anthropic/claude-opus-5-6": "Anthropic's larger model. Costs about twice as much. Not tested on our benchmark yet.",
  "anthropic/claude-haiku-5-5": "The fastest and cheapest: a small pull request costs well under 1 cent. Not tested on our benchmark yet.",
};

export const PROVIDERS: Provider[] = [
  { id: "anthropic", label: "Anthropic (Claude)", keyHint: "sk-ant-...", models: ["claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5"], docs: "https://console.anthropic.com/settings/keys" },
  { id: "openai", label: "OpenAI", keyHint: "sk-...", models: [], docs: "https://platform.openai.com/api-keys" },
  { id: "gemini", label: "Google Gemini", keyHint: "AIza...", models: [], docs: "https://aistudio.google.com/apikey" },
  { id: "groq", label: "Groq", keyHint: "gsk_...", models: [], docs: "https://console.groq.com/keys" },
  { id: "mistral", label: "Mistral", keyHint: "", models: [], docs: "https://console.mistral.ai/api-keys" },
  { id: "deepseek", label: "DeepSeek", keyHint: "sk-...", models: [], docs: "https://platform.deepseek.com/api_keys" },
  { id: "xai", label: "xAI (Grok)", keyHint: "xai-...", models: [], docs: "https://console.x.ai" },
  { id: "openrouter", label: "OpenRouter", keyHint: "sk-or-...", models: [], docs: "https://openrouter.ai/keys" },
  { id: "together_ai", label: "Together AI", keyHint: "", models: [], docs: "https://api.together.ai/settings/api-keys" },
  { id: "fireworks_ai", label: "Fireworks AI", keyHint: "fw_...", models: [], docs: "https://fireworks.ai/account/api-keys" },
  { id: "cohere", label: "Cohere", keyHint: "", models: [], docs: "https://dashboard.cohere.com/api-keys" },
];

export const RECOMMENDED = { provider: "anthropic", model: "claude-sonnet-5-6" };

export function providerById(id: string): Provider | undefined {
  return PROVIDERS.find((p) => p.id === id);
}
