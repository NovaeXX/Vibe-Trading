import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  clearConnectionSettings,
  CONNECTION_STORAGE_KEY,
  loadConnectionSettings,
  saveConnectionSettings,
} from "./connectionSettings";
import {
  addServerWatchlistItem,
  connect,
  ensureDailyReport,
  generateDailyReport,
  removeServerWatchlistItem,
} from "./api";

describe("connection settings", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("stores a personal key only in browser settings", () => {
    saveConnectionSettings({
      provider: "openai",
      model: "gpt-5-mini",
      baseUrl: "https://api.openai.com/v1",
      apiKey: "personal-key",
    });

    expect(loadConnectionSettings()).toEqual({
      provider: "openai",
      model: "gpt-5-mini",
      baseUrl: "https://api.openai.com/v1",
      apiKey: "personal-key",
    });
    expect(window.localStorage.getItem(CONNECTION_STORAGE_KEY)).toContain("personal-key");
  });

  it("reports when browser storage cannot persist connection settings", () => {
    const storageFailure = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });

    expect(saveConnectionSettings({
      provider: "openai",
      model: "gpt-5-mini",
      baseUrl: "https://api.openai.com/v1",
      apiKey: "personal-key",
    })).toBe(false);

    storageFailure.mockRestore();
  });

  it("does not crash when browser storage blocks clearing connection settings", () => {
    const storageFailure = vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new Error("blocked");
    });

    expect(() => clearConnectionSettings()).not.toThrow();

    storageFailure.mockRestore();
  });

  it("uses the unified connect request and market-aware watchlist paths", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          authorized: true,
          expires_at: null,
          scope: "member",
          personal_api_enabled: true,
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          market: "US",
          symbol: "7203",
          name: "Toyota US",
          added_at: "2026-07-15T00:00:00Z",
        }),
      })
      .mockResolvedValueOnce({ ok: true, status: 204 });
    vi.stubGlobal("fetch", fetchMock);

    await connect({
      credential: "credential",
      provider: "openai",
      model: "gpt-5-mini",
      base_url: "https://api.openai.com/v1",
    });
    await addServerWatchlistItem({ market: "US", symbol: "7203", name: "Toyota US" });
    await removeServerWatchlistItem({ market: "JP", symbol: "7203" });

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/novae/v1/auth/connect", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        credential: "credential",
        provider: "openai",
        model: "gpt-5-mini",
        base_url: "https://api.openai.com/v1",
      }),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/novae/v1/watchlists/items", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ market: "US", symbol: "7203", name: "Toyota US" }),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/novae/v1/watchlists/items/JP/7203", expect.objectContaining({
      method: "DELETE",
    }));
  });

  it("submits a personal key only with the current report task", async () => {
    saveConnectionSettings({
      provider: "openai",
      model: "gpt-5-mini",
      baseUrl: "https://api.openai.com/v1",
      apiKey: "browser-only-key",
    });
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ report: null, refresh_job: null, message: null }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await ensureDailyReport();
    await generateDailyReport();

    const expectedBody = JSON.stringify({
      analysis: {
        kind: "personal_api",
        provider: "openai",
        model: "gpt-5-mini",
        base_url: "https://api.openai.com/v1",
        api_key: "browser-only-key",
      },
    });
    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/novae/v1/reports/daily/ensure", expect.objectContaining({
      method: "POST",
      body: expectedBody,
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/novae/v1/reports/daily/generate", expect.objectContaining({
      method: "POST",
      body: expectedBody,
    }));
  });
});
