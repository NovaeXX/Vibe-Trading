import type { LLMProviderOption, UserLLMRunConfig } from "@/lib/api";

const STORAGE_KEY = "vibe_trading_browser_llm_config";
const LEGACY_BERKSHIRE_STORAGE_KEY = "berkshire_user_llm_config";

export type BrowserModelSettings = UserLLMRunConfig & {
  enabled: boolean;
  base_url: string;
  api_key: string;
  reasoning_effort: string;
};

export function defaultBrowserModelSettings(provider?: LLMProviderOption): BrowserModelSettings {
  return {
    enabled: false,
    provider: provider?.name || "openrouter",
    model_name: provider?.default_model || "deepseek/deepseek-v4-pro",
    base_url: provider?.default_base_url || "https://openrouter.ai/api/v1",
    api_key: "",
    temperature: 0,
    timeout_seconds: 120,
    max_retries: 2,
    reasoning_effort: "",
  };
}

function parseStoredSettings(raw: string | null): Partial<BrowserModelSettings> | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<BrowserModelSettings>;
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

export function hasBrowserModelSettings(): boolean {
  return Boolean(
    parseStoredSettings(window.localStorage.getItem(STORAGE_KEY))
      || parseStoredSettings(window.localStorage.getItem(LEGACY_BERKSHIRE_STORAGE_KEY)),
  );
}

export function loadBrowserModelSettings(provider?: LLMProviderOption): BrowserModelSettings {
  const fallback = defaultBrowserModelSettings(provider);
  const parsed =
    parseStoredSettings(window.localStorage.getItem(STORAGE_KEY))
    || parseStoredSettings(window.localStorage.getItem(LEGACY_BERKSHIRE_STORAGE_KEY));

  if (!parsed) return fallback;
  return {
    ...fallback,
    ...parsed,
    enabled: parsed.enabled === true,
    provider: typeof parsed.provider === "string" ? parsed.provider : fallback.provider,
    model_name: typeof parsed.model_name === "string" ? parsed.model_name : fallback.model_name,
    base_url: typeof parsed.base_url === "string" ? parsed.base_url : fallback.base_url,
    api_key: typeof parsed.api_key === "string" ? parsed.api_key : "",
    reasoning_effort: typeof parsed.reasoning_effort === "string" ? parsed.reasoning_effort : "",
  };
}

export function saveBrowserModelSettings(settings: BrowserModelSettings): void {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
}

export function clearBrowserModelSettings(): void {
  window.localStorage.removeItem(STORAGE_KEY);
  window.localStorage.removeItem(LEGACY_BERKSHIRE_STORAGE_KEY);
}

export function normalizeBrowserModelConfig(settings: BrowserModelSettings): UserLLMRunConfig {
  return {
    provider: settings.provider.trim(),
    model_name: settings.model_name.trim(),
    base_url: settings.base_url?.trim() || undefined,
    api_key: settings.api_key?.trim() || undefined,
    temperature: Number(settings.temperature) || 0,
    timeout_seconds: Number(settings.timeout_seconds) || 120,
    max_retries: Number(settings.max_retries) || 2,
    reasoning_effort: settings.reasoning_effort?.trim() || undefined,
  };
}

export function loadSavedBrowserModelConfig(): UserLLMRunConfig | null {
  const settings = loadBrowserModelSettings();
  if (!settings.enabled) return null;
  const provider = settings.provider.trim().toLowerCase();
  const apiKey = settings.api_key.trim();
  if (!apiKey && !["openai-codex", "openai_codex", "ollama"].includes(provider)) {
    return null;
  }
  return normalizeBrowserModelConfig(settings);
}
