import { afterEach, describe, expect, it, vi } from "vitest";

import { getStockKline } from "./api";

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
