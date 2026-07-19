import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createPortfolioPosition,
  deletePortfolioPosition,
  diagnoseStock,
  getPortfolioPositions,
  getStockKline,
  updatePortfolioPosition,
} from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("getStockKline", () => {
  it("requests enough daily bars for MA200 and a useful visible window", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: vi.fn().mockResolvedValue({
        meta: {},
        code: "600001",
        exchange: "SH",
        interval: "1d",
        bars: [],
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await getStockKline("600001");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/novae/v1/stocks/600001/kline?interval=1d&limit=260",
      expect.objectContaining({ cache: "no-store" }),
    );
  });
});

describe("portfolio and diagnosis APIs", () => {
  it("reads, creates, edits, and removes A-share positions with session credentials", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({ items: [], quote_warning: null }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await getPortfolioPositions();
    await createPortfolioPosition({
      market: "A",
      symbol: "600001",
      name: "甲公司",
      quantity: 500,
      average_cost: 10.2,
    });
    await updatePortfolioPosition("A", "600001", { quantity: 600 });
    fetchMock.mockResolvedValueOnce({ ok: true, status: 204, json: vi.fn() });
    await deletePortfolioPosition("A", "600001");

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/novae/v1/portfolios/positions",
      expect.objectContaining({ credentials: "same-origin" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/novae/v1/portfolios/positions",
      expect.objectContaining({ method: "POST", credentials: "same-origin" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/novae/v1/portfolios/positions/A/600001",
      expect.objectContaining({ method: "PATCH", credentials: "same-origin" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      4,
      "/api/novae/v1/portfolios/positions/A/600001",
      expect.objectContaining({ method: "DELETE", credentials: "same-origin" }),
    );
  });

  it("runs diagnosis only after an explicit request and supports a force refresh", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({ code: "600001" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await diagnoseStock("600001", { forceRefresh: true });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/novae/v1/stocks/600001/diagnosis?force_refresh=true",
      expect.objectContaining({ method: "POST", credentials: "same-origin" }),
    );
  });
});
