import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createPortfolioPosition,
  deletePortfolioPosition,
  diagnoseStock,
  auctionApiLogger,
  type AuctionScoreBreakdown,
  getAuctionDetail,
  getAuctionObservationDetail,
  getAuctionPerformance,
  getAuctionRanking,
  getPortfolioPositions,
  getStockKline,
  refreshAuction,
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

describe("auction strategy APIs", () => {
  it("reads cached ranking, performance, and detail endpoints", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({}),
    });
    vi.stubGlobal("fetch", fetchMock);

    await getAuctionRanking();
    await getAuctionPerformance();
    await getAuctionDetail("600001");
    await getAuctionObservationDetail("600001");

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/novae/v1/radar/auction",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/novae/v1/radar/auction/performance",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/novae/v1/radar/auction/600001",
      expect.objectContaining({ cache: "no-store" }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      4,
      "/api/novae/v1/radar/auction/observations/600001",
      expect.objectContaining({ cache: "no-store" }),
    );
  });

  it("uses an authenticated POST only for an explicit refresh", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({}),
    });
    vi.stubGlobal("fetch", fetchMock);

    await refreshAuction();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/novae/v1/radar/auction/refresh",
      expect.objectContaining({ method: "POST", credentials: "same-origin" }),
    );
  });

  it("normalizes an empty runtime snapshot before it reaches the page", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({ data: {}, recommended_poll_ms: 200 }),
    }));

    const result = await getAuctionRanking();

    expect(result.data.rows).toEqual([]);
    expect(result.data.observation_rows).toEqual([]);
    expect(result.data.review_rows).toEqual([]);
    expect(result.data.trade_rows).toEqual([]);
    expect(result.data.review_trade_date).toBeNull();
    expect(result.data.warnings).toEqual([]);
    expect(result.data.view_mode).toBe("review");
    expect(result.data.target_trade_date).toBeNull();
    expect(result.phase).toBe("closed");
    expect(result.recommended_poll_ms).toBe(1000);
  });

  it("preserves the closed review payload and its simulated trades", async () => {
    const trade = {
      id: "trade-1",
      signal_id: "signal-1",
      strategy_version: "auction-board-v1.4.0",
      code: "600001",
      exchange: "SH",
      name: "复盘先锋",
      state: "closed",
      entry_timestamp: "2026-08-10T09:30:00+08:00",
      entry_price: 12.3,
      highest_price: 13.2,
      mark_price: 12.9,
      mark_return_pct: 4.88,
      mark_timestamp: "2026-08-11T14:55:00+08:00",
      weakness_confirmations: 2,
      pending_exit_reason: null,
      exit_timestamp: "2026-08-11T14:55:00+08:00",
      exit_price: 12.9,
      exit_reason: "T+1 尾盘趋势转弱",
      return_pct: 4.88,
      holding_trade_days: 1,
      last_evaluated_at: "2026-08-11T14:55:00+08:00",
      created_at: "2026-08-10T09:30:01+08:00",
      updated_at: "2026-08-11T14:55:01+08:00",
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: {
          strategy_version: "auction-board-v1.4.0",
          phase: "closed",
          view_mode: "review",
          target_trade_date: "2026-08-12",
          review_trade_date: "2026-08-11",
          review_rows: [],
          trade_rows: [trade],
          observation_rows: [],
          rows: [],
          warnings: [],
        },
        phase: "closed",
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.data.view_mode).toBe("review");
    expect(result.data.review_trade_date).toBe("2026-08-11");
    expect(result.data.review_rows).toEqual([]);
    expect(result.data.trade_rows).toEqual([trade]);
  });

  it("preserves observation rows and stage metadata", async () => {
    const observationRow = {
      observation: {
        id: "observation-600001",
        target_trade_date: "2026-08-05",
        source_trade_date: "2026-08-04",
        strategy_version: "auction-board-v1.1.0",
        candidate: {
          code: "600001",
          exchange: "SH",
          name: "测试股份",
          priority: 1,
          sources: ["limit_up"],
        },
        score: 78,
        tier: "core",
        breakdown: {
          board_acceptance: 30,
          sector_theme: 20,
          popularity_fund: 14,
          market_sentiment: 14,
          dragon_tiger_adjustment: 0,
          total: 78,
          coverage_pct: 100,
          missing_reasons: {},
        },
        risk_gate: "passed",
        risk_flags: [],
        dragon_tiger_state: "verified_not_listed",
        evidence: {},
        created_at: "2026-08-04T16:00:00+08:00",
        updated_at: "2026-08-04T16:00:00+08:00",
      },
      quote: null,
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: {
          strategy_version: "auction-board-v1.1.0",
          phase: "closed",
          view_mode: "observation",
          target_trade_date: "2026-08-05",
          observation_rows: [observationRow],
          rows: [],
          warnings: [],
        },
        updated_at: "2026-08-04T16:00:00+08:00",
        phase: "closed",
        recommended_poll_ms: 300000,
        degraded: false,
        last_error: null,
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.data.view_mode).toBe("observation");
    expect(result.data.target_trade_date).toBe("2026-08-05");
    expect(result.data.observation_rows).toEqual([observationRow]);
  });

  it("uses data phase and logs a structured warning when runtime phases disagree", async () => {
    const warn = vi.spyOn(auctionApiLogger, "warn").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: { phase: "auction_preview" },
        phase: "closed",
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.phase).toBe("auction_preview");
    expect(result.data.phase).toBe("auction_preview");
    expect(result.data.rows).toEqual([]);
    expect(result.data.observation_rows).toEqual([]);
    expect(result.data.warnings).toEqual([]);
    expect(warn).toHaveBeenCalledWith({
      event: "auction_phase_mismatch",
      top_level_phase: "closed",
      data_phase: "auction_preview",
    });
  });

  it("uses a valid data phase without warning when the top-level phase is absent", async () => {
    const warn = vi.spyOn(auctionApiLogger, "warn").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: { phase: "auction_preview" },
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.phase).toBe("auction_preview");
    expect(result.data.phase).toBe("auction_preview");
    expect(warn).not.toHaveBeenCalled();
  });

  it("preserves the backend early intraday phase instead of falling back to closed", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: { phase: "early_intraday", view_mode: "formal" },
        phase: "early_intraday",
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.phase).toBe("early_intraday");
    expect(result.data.phase).toBe("early_intraday");
    expect(result.data.view_mode).toBe("formal");
  });

  it("preserves the source phase marker on a cross-stage degraded snapshot", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: vi.fn().mockResolvedValue({
        data: {
          phase: "closed",
          view_mode: "formal",
          stale_from_phase: "auction_final",
          rows: [],
        },
        phase: "closed",
        degraded: true,
      }),
    }));

    const result = await getAuctionRanking();

    expect(result.data.stale_from_phase).toBe("auction_final");
    expect(result.degraded).toBe(true);
  });

  it("models Task 4 coverage and missing-evidence fields for formal scores", () => {
    const breakdown: AuctionScoreBreakdown = {
      market_sentiment: 15,
      sector_strength: 15,
      previous_board: 20,
      final_auction: 25,
      popularity_fund: 8,
      total: 83,
      inputs: {},
      missing_reasons: { sector: "板块相对涨幅暂不可用" },
      coverage_pct: 95,
      critical_missing_reasons: {},
      auxiliary_missing_reasons: { sector: "板块相对涨幅暂不可用" },
    };

    expect(breakdown.coverage_pct).toBe(95);
    expect(breakdown.critical_missing_reasons).toEqual({});
    expect(breakdown.auxiliary_missing_reasons).toEqual({ sector: "板块相对涨幅暂不可用" });
  });
});
