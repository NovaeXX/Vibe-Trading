import { describe, expect, it, beforeEach } from "vitest";
import {
  clearBrowserModelSettings,
  defaultBrowserModelSettings,
  loadBrowserModelSettings,
  loadSavedBrowserModelConfig,
  saveBrowserModelSettings,
} from "../browserModelSettings";

describe("browserModelSettings", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("returns provider defaults when nothing is saved", () => {
    const settings = loadBrowserModelSettings({
      name: "openrouter",
      label: "OpenRouter",
      base_url_env: "OPENAI_API_BASE",
      default_model: "openai/gpt-5.1",
      default_base_url: "https://openrouter.ai/api/v1",
      api_key_required: true,
    });

    expect(settings.provider).toBe("openrouter");
    expect(settings.model_name).toBe("openai/gpt-5.1");
    expect(settings.base_url).toBe("https://openrouter.ai/api/v1");
  });

  it("does not send blank api-key provider settings", () => {
    saveBrowserModelSettings(defaultBrowserModelSettings());

    expect(loadSavedBrowserModelConfig()).toBeNull();
  });

  it("does not send old browser model settings unless explicitly enabled", () => {
    saveBrowserModelSettings({
      ...defaultBrowserModelSettings(),
      provider: "openai",
      model_name: "gpt-5.5",
      base_url: "https://api.openai.com/v1",
      api_key: "looks-like-a-key",
    });

    expect(loadSavedBrowserModelConfig()).toBeNull();
  });

  it("sends browser model settings after the user enables them", () => {
    saveBrowserModelSettings({
      ...defaultBrowserModelSettings(),
      enabled: true,
      provider: "openai",
      model_name: "gpt-5.5",
      base_url: "https://api.openai.com/v1",
      api_key: "looks-like-a-key",
    });

    expect(loadSavedBrowserModelConfig()).toMatchObject({
      provider: "openai",
      model_name: "gpt-5.5",
    });
  });

  it("allows Codex login provider without a browser API key", () => {
    saveBrowserModelSettings({
      ...defaultBrowserModelSettings(),
      enabled: true,
      provider: "openai-codex",
      model_name: "openai-codex/gpt-5.3-codex",
      base_url: "https://chatgpt.com/backend-api/codex/responses",
      api_key: "",
    });

    expect(loadSavedBrowserModelConfig()).toMatchObject({
      provider: "openai-codex",
      model_name: "openai-codex/gpt-5.3-codex",
    });
  });

  it("clears both current and legacy browser storage", () => {
    window.localStorage.setItem("vibe_trading_browser_llm_config", "{}");
    window.localStorage.setItem("berkshire_user_llm_config", "{}");

    clearBrowserModelSettings();

    expect(window.localStorage.getItem("vibe_trading_browser_llm_config")).toBeNull();
    expect(window.localStorage.getItem("berkshire_user_llm_config")).toBeNull();
  });
});
