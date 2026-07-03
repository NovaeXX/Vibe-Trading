import type { LLMProviderOption, UserLLMRunConfig } from "@/lib/api";

const STORAGE_KEY = "berkshire_user_llm_config";

export type BerkshireLLMSettings = UserLLMRunConfig;

export function defaultBerkshireLLMSettings(provider?: LLMProviderOption): BerkshireLLMSettings {
  return {
    provider: provider?.name || "openai",
    model_name: provider?.default_model || "gpt-5.5",
    base_url: provider?.default_base_url || "https://api.openai.com/v1",
    api_key: "",
    temperature: 0,
    timeout_seconds: 120,
    max_retries: 2,
    reasoning_effort: "",
  };
}

export function loadBerkshireLLMSettings(provider?: LLMProviderOption): BerkshireLLMSettings {
  const fallback = defaultBerkshireLLMSettings(provider);
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<BerkshireLLMSettings>;
    return {
      ...fallback,
      ...parsed,
      api_key: typeof parsed.api_key === "string" ? parsed.api_key : "",
    };
  } catch {
    return fallback;
  }
}

export function saveBerkshireLLMSettings(settings: BerkshireLLMSettings): void {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
}

export function clearBerkshireLLMSettings(): void {
  window.localStorage.removeItem(STORAGE_KEY);
}
