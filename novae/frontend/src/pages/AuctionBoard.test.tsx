import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuctionPerformancePayload, AuctionRankingPayload } from "../lib/api";
import { AuctionBoardPage } from "./AuctionBoard";

const ranking: AuctionRankingPayload = {
  data: {
    strategy_version: "auction-board-v1.0.0",
    phase: "open_execution",
    view_mode: "formal",
    target_trade_date: "2026-08-03",
    observation_rows: [],
    rows: [
      {
        signal: {
          id: "signal-1",
          trade_date: "2026-08-03",
          code: "600001",
          exchange: "SH",
          name: "竞价先锋",
          strategy_version: "auction-board-v1.0.0",
          score: 78.5,
          formal_state: "triggered",
          breakdown: {
            market_sentiment: 15,
            sector_strength: 15,
            previous_board: 20,
            final_auction: 20,
            popularity_fund: 8.5,
            total: 78.5,
            inputs: {
              candidate: { industry: "光模块", previous_limit_days: 2, reason: "算力需求" },
              advancement_rate: 42,
            },
            missing_reasons: {},
          },
          final_auction: {
            trade_date: "2026-08-03",
            source_timestamp: "2026-08-03T09:25:00+08:00",
            price: 12.3,
            previous_close: 11.8,
            limit_up: 12.98,
            volume: 1200000,
            amount: 14800000,
            source: "tencent",
          },
          risk_gate: "passed",
          risk_flags: [],
          created_at: "2026-08-03T09:25:01+08:00",
        },
        execution_state: "allow",
        execution_reason: "开盘价格与成交压力确认，可按轻仓计划执行",
        quote: {
          code: "600001",
          exchange: "SH",
          name: "竞价先锋",
          price: 12.45,
          pct: 5.51,
          volume: 1800000,
          amount: 22400000,
          turnover: 2.1,
          timestamp: "2026-08-03T09:31:00+08:00",
        },
      },
    ],
    warnings: [],
  },
  updated_at: "2026-08-03T09:31:00+08:00",
  phase: "open_execution",
  recommended_poll_ms: 1000,
  degraded: false,
  last_error: null,
};

const performance: AuctionPerformancePayload = {
  strategy_version: "auction-board-v1.0.0",
  formal_signal_count: 5,
  triggered_signal_count: 2,
  execution_sample_count: 0,
  baseline_sample_count: 0,
  covered_trade_days: 1,
  ready: false,
  minimum_samples: 30,
  minimum_trade_days: 10,
  win_rate_1d: null,
  win_rate_3d: null,
  win_rate_5d: null,
  baseline_win_rate_1d: null,
  average_return_1d: null,
  median_return_1d: null,
  average_return_3d: null,
  average_return_5d: null,
  average_max_favorable_1d: null,
  average_max_adverse_1d: null,
  daily_equal_weight_win_rate: null,
  next_day_limit_up_rate: null,
  execution_coverage_pct: null,
  cancel_count: 0,
  untradeable_count: 0,
  missed_opportunity_rate: null,
  maximum_drawdown_pct: null,
};

const originalMatchMedia = window.matchMedia;

afterEach(() => {
  window.matchMedia = originalMatchMedia;
  vi.useRealTimers();
});

describe("AuctionBoardPage", () => {
  it("prioritizes the formal signal and live execution decision on desktop", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("竞价先锋")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "竞价打板" })).toBeInTheDocument();
    expect(screen.getAllByText("正式触发").length).toBeGreaterThan(0);
    expect(screen.getAllByText("执行条件已确认").length).toBeGreaterThan(0);
    expect(screen.getByRole("columnheader", { name: "竞价涨幅" })).toBeInTheDocument();
    expect(screen.queryByText(/个股.*胜率/)).not.toBeInTheDocument();
  });

  it("uses a three-level decision card without overflowing on mobile", async () => {
    window.matchMedia = () => ({
      matches: true,
      media: "(max-width: 767px)",
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => true,
    } as MediaQueryList);
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const card = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(within(card).getByText("竞价先锋")).toBeInTheDocument();
    expect(within(card).getByText("78.50")).toBeInTheDocument();
    expect(within(card).getByText("执行条件已确认")).toBeInTheDocument();
    expect(within(card).getByText("光模块")).toBeInTheDocument();
    expect(within(card).getByText("2板")).toBeInTheDocument();
    expect(within(card).getByText("算力需求")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "打开筛选" }));
    expect(screen.getByRole("combobox", { name: "连板层级" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "题材板块" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "风险状态" })).toBeInTheDocument();
  });

  it("polls cached snapshots once per second during the execution window", async () => {
    vi.useFakeTimers();
    const loadAuction = vi.fn().mockResolvedValue(ranking);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
  });

  it("uses the authorized refresh action only after the user asks", async () => {
    const user = userEvent.setup();
    const refreshAuction = vi.fn().mockResolvedValue(ranking);
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        refreshAuction={refreshAuction}
      />,
    );

    await screen.findByText("竞价先锋");
    expect(refreshAuction).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "刷新数据" }));
    expect(refreshAuction).toHaveBeenCalledTimes(1);
  });

  it("keeps rendering while the runtime is building its first snapshot", async () => {
    const bootingSnapshot = {
      ...ranking,
      data: {},
      phase: "closed",
      updated_at: null,
    } as unknown as AuctionRankingPayload;

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(bootingSnapshot)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByRole("heading", { name: "竞价打板" })).toBeInTheDocument();
    expect(screen.queryByTestId("mobile-ranking-row")).not.toBeInTheDocument();
  });

  it("does not let an older poll overwrite a manual refresh", async () => {
    let resolvePoll!: (value: AuctionRankingPayload) => void;
    const staleRanking = {
      ...ranking,
      data: {
        ...ranking.data,
        rows: ranking.data.rows.map((row) => ({
          ...row,
          signal: { ...row.signal, name: "旧竞价快照" },
        })),
      },
    };
    const loadAuction = vi.fn().mockReturnValue(new Promise<AuctionRankingPayload>((resolve) => {
      resolvePoll = resolve;
    }));

    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        refreshAuction={vi.fn().mockResolvedValue(ranking)}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
    expect(await screen.findByText("竞价先锋")).toBeInTheDocument();
    await act(async () => resolvePoll(staleRanking));
    expect(screen.queryByText("旧竞价快照")).not.toBeInTheDocument();
  });

  it("keeps an open detail synchronized with the latest snapshot", async () => {
    vi.useFakeTimers();
    const updatedRanking = {
      ...ranking,
      data: {
        ...ranking.data,
        rows: ranking.data.rows.map((row) => ({
          ...row,
          execution_state: "cancel" as const,
          execution_reason: "开盘承接转弱，取消参与",
        })),
      },
    };
    const loadAuction = vi.fn()
      .mockResolvedValueOnce(ranking)
      .mockResolvedValue(updatedRanking);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    fireEvent.click(screen.getByText("竞价先锋"));
    expect(screen.getByRole("tab", { name: "竞价" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "日K线" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "公司公告" })).toBeInTheDocument();
    expect(screen.getAllByText("执行条件已确认").length).toBeGreaterThan(0);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getAllByText("取消参与").length).toBeGreaterThan(0);
    expect(screen.getByText("开盘承接转弱，取消参与")).toBeInTheDocument();
  });
});
