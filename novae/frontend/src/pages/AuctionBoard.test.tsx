import { readFileSync } from "node:fs";

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  AuctionObservation,
  AuctionPerformancePayload,
  AuctionRankingPayload,
} from "../lib/api";
import { AuctionBoardPage } from "./AuctionBoard";

const styles = readFileSync("src/styles.css", "utf8");

function lastCssRule(selector: string) {
  const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return Array.from(styles.matchAll(new RegExp(`${escapedSelector}\\s*\\{([^}]*)\\}`, "gs"))).at(-1)?.[1] ?? "";
}

const ranking: AuctionRankingPayload = {
  data: {
    strategy_version: "auction-board-v1.0.0",
    phase: "open_execution",
    view_mode: "formal",
    target_trade_date: "2026-08-03",
    review_trade_date: null,
    review_rows: [],
    trade_rows: [],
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
              candidate: { industry: "光模块", previous_limit_days: 2, board_stat: "2天2板", reason: "算力需求" },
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
  completed_trade_count: 0,
  closed_trades: [],
  open_trade_count: 0,
  open_trades: [],
  trade_win_rate: null,
  average_trade_return: null,
  average_open_return: null,
  trade_maximum_drawdown_pct: null,
};

function reviewRanking(): AuctionRankingPayload {
  const trade = {
    id: "trade-1",
    signal_id: "signal-1",
    strategy_version: "auction-board-v1.4.0",
    code: "600001",
    exchange: "SH" as const,
    name: "竞价先锋",
    state: "closed" as const,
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
  return {
    ...ranking,
    data: {
      ...ranking.data,
      phase: "closed",
      view_mode: "review",
      review_trade_date: "2026-08-11",
      review_rows: [{ ...ranking.data.rows[0], trade }],
      trade_rows: [trade],
      observation_rows: observationRanking().data.observation_rows,
      rows: [],
    },
    phase: "closed",
    updated_at: "2026-08-11T15:05:00+08:00",
    recommended_poll_ms: 300_000,
  } as AuctionRankingPayload;
}

const observation: AuctionObservation = {
  id: "observation-1",
  target_trade_date: "2026-08-04",
  source_trade_date: "2026-08-03",
  strategy_version: "auction-board-v1.1.0",
  candidate: {
    code: "600001",
    exchange: "SH",
    name: "观察先锋",
    priority: 1,
    sources: ["limit-up"],
    industry: "光模块",
    reason: "算力需求",
    previous_limit_days: 2,
    board_stat: "2天2板",
  },
  score: 76.4,
  tier: "core",
  breakdown: {
    board_acceptance: 26,
    sector_theme: 20,
    popularity_fund: 15,
    market_sentiment: 13,
    dragon_tiger_adjustment: 2.4,
    total: 76.4,
    coverage_pct: 90,
    missing_reasons: {},
  },
  risk_gate: "passed",
  risk_flags: [],
  dragon_tiger_state: "verified_not_listed",
  evidence: {},
  created_at: "2026-08-03T15:05:00+08:00",
  updated_at: "2026-08-03T15:05:00+08:00",
};

function observationRanking(
  viewMode: "observation" | "preview" = "observation",
  tier: "core" | "reserve" = "core",
): AuctionRankingPayload {
  return {
    ...ranking,
    data: {
      ...ranking.data,
      strategy_version: "auction-board-v1.1.0",
      phase: viewMode === "preview" ? "auction_preview" : "closed",
      view_mode: viewMode,
      target_trade_date: "2026-08-04",
      observation_rows: [{
        observation: { ...observation, tier },
        quote: {
          code: "600001",
          exchange: "SH",
          name: "观察先锋",
          price: viewMode === "preview" ? 12.16 : 12.3,
          pct: viewMode === "preview" ? 3.05 : 4.24,
          volume: 900_000,
          amount: 10_944_000,
          turnover: 1.1,
          timestamp: viewMode === "preview" ? "2026-08-04T09:18:00+08:00" : "2026-08-03T15:00:00+08:00",
        },
      }],
      rows: [],
    },
    phase: viewMode === "preview" ? "auction_preview" : "closed",
    updated_at: viewMode === "preview" ? "2026-08-04T09:18:00+08:00" : "2026-08-03T15:05:00+08:00",
    recommended_poll_ms: viewMode === "preview" ? 1_000 : 300_000,
  };
}

const originalMatchMedia = window.matchMedia;

afterEach(() => {
  window.matchMedia = originalMatchMedia;
  window.localStorage.clear();
  vi.useRealTimers();
});

describe("AuctionBoardPage", () => {
  it("defaults the closed market to review and exposes observation and trade tabs", async () => {
    const { container } = render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(reviewRanking())}
        loadPerformance={vi.fn().mockResolvedValue({
          ...performance,
          completed_trade_count: 1,
          closed_trades: reviewRanking().data.trade_rows.filter((trade) => trade.state === "closed").slice(0, 1),
          trade_win_rate: 100,
        })}
      />,
    );

    expect(await screen.findByRole("heading", { name: "收盘复盘" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "今日复盘" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "次日观察" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "交易记录" })).toBeInTheDocument();
    expect(screen.getByText("模拟交易胜率")).toBeInTheDocument();
    expect(screen.getAllByText("已卖出").length).toBeGreaterThan(0);
    expect(screen.queryByText("仅为策略模拟成交，不代表券商真实交易")).not.toBeInTheDocument();
    expect(screen.queryByText("模拟持仓")).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "龙虎榜结论" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "次日观察" }));
    expect(await screen.findByText("观察先锋")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "交易记录" }));
    expect(screen.getByText("T+1 尾盘趋势转弱")).toBeInTheDocument();
    const tradeViewport = container.querySelector<HTMLElement>(".auction-trade-table-wrap");
    expect(tradeViewport).not.toBeNull();
    if (tradeViewport) {
      fireEvent.scroll(tradeViewport, { target: { scrollTop: 24 } });
    }
    expect(container.querySelector(".auction-page")).toHaveAttribute("data-list-scrolled", "true");
  });
  it("opens all unsold simulated holdings and loads details outside the current ranking", async () => {
    const historicalTrade = {
      ...reviewRanking().data.trade_rows[0],
      state: "exit_pending" as const,
      exit_timestamp: null,
      exit_price: null,
      exit_reason: null,
      return_pct: null,
      mark_price: 12.8,
      mark_return_pct: 4.07,
      mark_timestamp: "2026-08-11T15:00:00+08:00",
      pending_exit_reason: "趋势转弱，等待卖出确认",
    };
    const loadDetail = vi.fn().mockResolvedValue({
      signal: ranking.data.rows[0].signal,
      execution_events: [],
      outcome: null,
      simulated_trade: historicalTrade,
      trade_events: [],
    });
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue({
          ...ranking,
          data: {
            ...ranking.data,
            rows: [],
            trade_rows: [],
          },
        })}
        loadPerformance={vi.fn().mockResolvedValue({
          ...performance,
          open_trade_count: 1,
          open_trades: [historicalTrade],
        })}
        loadDetail={loadDetail}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: "查看持仓中的 1 只股票" }));
    expect(screen.getByRole("heading", { name: "持仓明细" })).toBeInTheDocument();
    expect(screen.getByText("等待卖出")).toBeInTheDocument();
    expect(screen.getByText("当前 / 卖出价")).toBeInTheDocument();
    expect(screen.getByText("12.80")).toBeInTheDocument();
    expect(screen.getByText("+4.07%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("row", { name: "查看等待卖出的竞价先锋详情" }));
    expect(loadDetail).toHaveBeenCalledWith("600001", undefined, "signal-1");
    expect(await screen.findByText("五项评分")).toBeInTheDocument();
  });

  it("shows missing open-trade valuation as unavailable", async () => {
    const unknownMarkTrade = {
      ...reviewRanking().data.trade_rows[0],
      state: "open" as const,
      exit_timestamp: null,
      exit_price: null,
      exit_reason: null,
      return_pct: null,
      mark_price: null,
      mark_return_pct: null,
      mark_timestamp: null,
      weakness_confirmations: 0,
    };
    const { container } = render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue({
          ...performance,
          open_trade_count: 1,
          open_trades: [unknownMarkTrade],
        })}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: "查看持仓中的 1 只股票" }));
    const row = container.querySelector(".auction-trade-table tbody tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLTableRowElement).getAllByRole("cell");
    expect(cells[3]).toHaveTextContent("--");
    expect(cells[4]).toHaveTextContent("--");
    expect(cells[4]).not.toHaveTextContent("0.00%");
  });

  it("does not show the buy alert before the user opens holdings", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue({
          ...performance,
          open_trade_count: 1,
          open_trades: [],
        })}
      />,
    );

    expect(await screen.findByText("竞价先锋")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "打板买入提醒" })).not.toBeInTheDocument();
  });

  it("opens a sold trade row with its original signal id", async () => {
    const closed = reviewRanking();
    const trade = closed.data.trade_rows[0];
    const loadDetail = vi.fn().mockResolvedValue({
      signal: ranking.data.rows[0].signal,
      execution_events: [],
      outcome: null,
      simulated_trade: trade,
      trade_events: [],
    });
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(closed)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        loadDetail={loadDetail}
      />,
    );

    fireEvent.click(await screen.findByRole("tab", { name: "交易记录" }));
    fireEvent.click(screen.getByRole("row", { name: "查看已卖出的竞价先锋详情" }));

    expect(loadDetail).toHaveBeenCalledWith("600001", undefined, "signal-1");
    expect(await screen.findByText("模拟交易")).toBeInTheDocument();
    expect(screen.getAllByText("T+1 尾盘趋势转弱").length).toBeGreaterThan(0);
  });

  it("retries a failed formal-signal detail request", async () => {
    const loadDetail = vi.fn()
      .mockRejectedValueOnce(new Error("详情加载失败"))
      .mockResolvedValue({
        signal: ranking.data.rows[0].signal,
        execution_events: [],
        outcome: null,
        simulated_trade: null,
        trade_events: [],
      });
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        loadDetail={loadDetail}
      />,
    );

    fireEvent.click(await screen.findByRole("row", { name: /竞价先锋/ }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("详情加载失败");
    fireEvent.click(within(alert).getByRole("button", { name: "重试" }));

    expect(loadDetail).toHaveBeenCalledTimes(2);
    expect(await screen.findByText("板块与市场情绪")).toBeInTheDocument();
  });

  it("never labels an opened market wait state as waiting for the open", async () => {
    const waitingExecution = {
      ...ranking,
      data: {
        ...ranking.data,
        rows: ranking.data.rows.map((row) => ({
          ...row,
          signal: { ...row.signal, formal_state: "confirm_open" as const },
          execution_state: "wait" as const,
          execution_reason: "盘中量价、板型或市场条件尚未共同确认",
        })),
      },
    };

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(waitingExecution)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("量价待确认")).toBeInTheDocument();
    expect(screen.queryByText("等待开盘")).not.toBeInTheDocument();
  });
  it("prioritizes the formal signal and live execution decision on desktop", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("竞价先锋")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "竞价打板" })).toBeInTheDocument();
    expect(screen.getAllByText("买入价 12.45").length).toBeGreaterThan(0);
    expect(screen.getByRole("columnheader", { name: "当前涨跌" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "竞价涨幅" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "连板" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "题材" })).not.toBeInTheDocument();
    expect(screen.queryByText(/个股.*胜率/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("竞价先锋"));
    expect(screen.getByText("题材")).toBeInTheDocument();
    expect(screen.getByText("光模块", { selector: ".auction-detail-lead strong" })).toBeInTheDocument();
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
    expect(card.closest(".mobile-ranking-list")).toHaveAttribute("data-variant", "auction");
    expect(within(card).getByText("打板分")).toBeInTheDocument();
    expect(within(card).getByText("竞价先锋")).toBeInTheDocument();
    expect(within(card).getByText("78.50")).toBeInTheDocument();
    expect(within(card).getByText("买入价 12.45")).toBeInTheDocument();
    expect(within(card).getByText("+5.51%")).toBeInTheDocument();
    expect(within(card).queryByText("光模块")).not.toBeInTheDocument();
    expect(within(card).getByText("2天2板")).toBeInTheDocument();
    expect(within(card).getByText("风险提示")).toBeInTheDocument();
    expect(card.querySelector(".mobile-ranking-meta > :first-child")).toHaveAttribute("data-mobile-field", "risk");
    expect(within(card).queryByText("2板")).not.toBeInTheDocument();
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

  it("keeps a triggered signal in confirmation state before execution is allowed", async () => {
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
    const waitingExecution = {
      ...ranking,
      data: {
        ...ranking.data,
        rows: ranking.data.rows.map((row) => ({ ...row, execution_state: "wait" as const })),
      },
    };

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(waitingExecution)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const card = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(within(card).getByText("量价待确认")).toBeInTheDocument();
  });

  it("shows the simulated holding state instead of another buy prompt during the session", async () => {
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
    const closedTrade = reviewRanking().data.trade_rows[0];
    const liveRanking = {
      ...ranking,
      data: {
        ...ranking.data,
        rows: ranking.data.rows.map((row) => ({
          ...row,
          trade: {
            ...closedTrade,
            state: "open" as const,
            exit_timestamp: null,
            exit_price: null,
            exit_reason: null,
            return_pct: null,
          },
        })),
      },
    };

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(liveRanking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const card = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(within(card).getByText("买入价 12.30")).toBeInTheDocument();
    expect(within(card).queryByText("执行买入")).not.toBeInTheDocument();
  });

  it("opens sold trade details from the win-rate card during the session", async () => {
    const soldTrade = reviewRanking().data.trade_rows[0];
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(ranking)}
        loadPerformance={vi.fn().mockResolvedValue({
          ...performance,
          completed_trade_count: 1,
          closed_trades: [soldTrade],
          trade_win_rate: 100,
          average_trade_return: soldTrade.return_pct,
        })}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: "查看已卖出的 1 笔交易" }));

    const dialog = screen.getByRole("dialog", { name: "已卖出明细" });
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByText("竞价先锋")).toBeInTheDocument();
    expect(within(dialog).getByText("浮动 / 策略收益")).toBeInTheDocument();
    expect(within(dialog).getByText("+4.88%")).toBeInTheDocument();
  });

  it("shows the frozen 09:25 price when a simulated auction order is pending", async () => {
    const pendingOrder = {
      ...ranking,
      data: {
        ...ranking.data,
        phase: "auction_final" as const,
        rows: ranking.data.rows.map((row) => ({
          ...row,
          execution_state: "pending_order" as const,
          quote: null,
        })),
      },
      phase: "auction_final" as const,
    };

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(pendingOrder)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect((await screen.findAllByText("挂单价 12.30")).length).toBeGreaterThan(0);
  });

  it("reserves mobile viewport height for auction candidates and centers the search icon", () => {
    const pageRule = lastCssRule(".auction-page");
    expect(pageRule).toContain("padding-bottom: calc(72px + env(safe-area-inset-bottom))");

    const searchIconRule = lastCssRule(".auction-filter-bar .ranking-search > svg");
    expect(searchIconRule).toContain("top: 50%");
    expect(searchIconRule).toContain("transform: translateY(-50%)");
    expect(searchIconRule).not.toContain("bottom:");

    expect(lastCssRule(".auction-performance-progress > div:nth-child(n + 3)")).toContain("display: none");
    expect(lastCssRule(".auction-performance-secondary")).toContain("display: none");

    const primaryRule = lastCssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-primary');
    const metaRule = lastCssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-meta');
    expect(primaryRule).toContain("--auction-mobile-columns");
    expect(metaRule).toContain("--auction-mobile-columns");
  });

  it("keeps win-rate analysis and candidate filters while compacting auction list chrome", async () => {
    window.matchMedia = vi.fn().mockImplementation(() => ({
      matches: true,
      media: "(max-width: 767px)",
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => true,
    } as MediaQueryList));
    const { container } = render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(observationRanking("observation"))}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("胜率分析")).toBeInTheDocument();
    const viewport = container.querySelector<HTMLElement>(".mobile-ranking-viewport");
    expect(viewport).not.toBeNull();
    Object.defineProperty(viewport!, "scrollTop", { configurable: true, value: 48 });
    fireEvent.scroll(viewport!);

    expect(container.querySelector(".auction-page")).toHaveAttribute("data-list-scrolled", "true");
    expect(screen.getByRole("tab", { name: "全部" })).toBeInTheDocument();
    await new Promise((resolve) => window.setTimeout(resolve, 200));
  });

  it("treats the early intraday window as live intraday market data", async () => {
    const earlyIntradayRanking = {
      ...ranking,
      data: {
        ...ranking.data,
        phase: "early_intraday",
      },
      phase: "early_intraday",
    } as unknown as AuctionRankingPayload;

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(earlyIntradayRanking)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("竞价先锋")).toBeInTheDocument();
    expect(screen.getByText("盘中实时")).toBeInTheDocument();
    expect(screen.getByText("盘中")).toBeInTheDocument();
    expect(screen.queryByText("已收盘")).not.toBeInTheDocument();
  });

  it("waits for the server-recommended preview interval instead of forcing a one-second poll", async () => {
    vi.useFakeTimers();
    const previewSnapshot = {
      ...observationRanking("preview"),
      recommended_poll_ms: 2_000,
    };
    const loadAuction = vi.fn().mockResolvedValue(previewSnapshot);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
  });

  it("honors the server-provided degraded snapshot backoff", async () => {
    vi.useFakeTimers();
    const degradedSnapshot = {
      ...observationRanking(),
      degraded: true,
      last_error: "报价源退避中",
      recommended_poll_ms: 7_500,
    };
    const loadAuction = vi.fn().mockResolvedValue(degradedSnapshot);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(7_499); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
  });

  it("identifies the source stage when showing a cross-stage stale snapshot", async () => {
    const staleSnapshot = {
      ...ranking,
      data: {
        ...ranking.data,
        phase: "closed",
        view_mode: "formal",
        stale_from_phase: "auction_final",
        warnings: ["跨阶段旧快照"],
      },
      phase: "closed",
      degraded: true,
      last_error: "上游暂不可用",
    } as unknown as AuctionRankingPayload;

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(staleSnapshot)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const noticeText = await screen.findByText(/旧快照来自正式信号阶段/);
    const notice = noticeText.closest("[role='status']");
    expect(notice).not.toBeNull();
    expect(notice).toHaveTextContent("旧快照来自正式信号阶段");
    expect(notice).toHaveTextContent("上游暂不可用");
  });

  it("keeps the degraded backoff when a polling timer overlaps a manual refresh", async () => {
    vi.useFakeTimers();
    const degradedSnapshot = {
      ...observationRanking(),
      degraded: true,
      last_error: "报价源退避中",
      recommended_poll_ms: 7_500,
    };
    let resolveManualRefresh: ((value: AuctionRankingPayload) => void) | undefined;
    const loadAuction = vi.fn()
      .mockResolvedValueOnce(degradedSnapshot)
      .mockImplementationOnce(() => new Promise<AuctionRankingPayload>((resolve) => {
        resolveManualRefresh = resolve;
      }))
      .mockResolvedValue(degradedSnapshot);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    fireEvent.click(screen.getByRole("button", { name: "刷新数据" }));
    await act(async () => { await Promise.resolve(); });
    expect(loadAuction).toHaveBeenCalledTimes(2);

    await act(async () => { await vi.advanceTimersByTimeAsync(7_500); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
    resolveManualRefresh?.(degradedSnapshot);
    await act(async () => { await Promise.resolve(); });

    await act(async () => { await vi.advanceTimersByTimeAsync(1_000); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(6_500); });
    expect(loadAuction).toHaveBeenCalledTimes(3);
  });

  it.each([
    ["zero", 0],
    ["negative", -1],
    ["NaN", Number.NaN],
    ["Infinity", Number.POSITIVE_INFINITY],
  ])("falls back to one second for an invalid %s polling recommendation", async (_label, recommendedPollMs) => {
    vi.useFakeTimers();
    const invalidSnapshot = {
      ...observationRanking("preview"),
      recommended_poll_ms: recommendedPollMs,
    };
    const loadAuction = vi.fn().mockResolvedValue(invalidSnapshot);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(999); });
    expect(loadAuction).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
  });

  it("refreshes the public snapshot with GET only after the user asks", async () => {
    const user = userEvent.setup();
    const refreshAuction = vi.fn().mockResolvedValue(ranking);
    const loadAuction = vi.fn().mockResolvedValue(ranking);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        refreshAuction={refreshAuction}
      />,
    );

    await screen.findByText("竞价先锋");
    expect(refreshAuction).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "刷新数据" }));
    expect(loadAuction).toHaveBeenCalledTimes(2);
    expect(refreshAuction).not.toHaveBeenCalled();
  });

  it("renders the closed-market core observation pool without formal-buy language", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(observationRanking())}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole("heading", { name: "次日观察" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("观察池，不是买入信号")).toBeInTheDocument();
    expect(screen.queryByText("正式触发")).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "最终竞价" })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "当前涨跌" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "当前报价" })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "昨日板型" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "龙虎榜结论" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "题材" })).not.toBeInTheDocument();
    expect(screen.getByText("观察先锋")).toBeInTheDocument();
  });

  it("shows priority and watch candidates together before applying a tier filter", async () => {
    const combined = observationRanking();
    const reserve = {
      ...combined.data.observation_rows[0],
      observation: {
        ...combined.data.observation_rows[0].observation,
        id: "observation-reserve",
        tier: "reserve" as const,
        score: 65.2,
        candidate: {
          ...combined.data.observation_rows[0].observation.candidate,
          code: "600002",
          name: "观察后备",
        },
      },
      quote: combined.data.observation_rows[0].quote ? {
        ...combined.data.observation_rows[0].quote,
        code: "600002",
        exchange: "SH",
        name: "观察后备",
      } : null,
    };
    combined.data.observation_rows = [...combined.data.observation_rows, reserve];

    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(combined)}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("观察先锋")).toBeInTheDocument();
    expect(screen.getByText("观察后备")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "重点" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "观察" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "观察" }));
    expect(screen.queryByText("观察先锋")).not.toBeInTheDocument();
    expect(screen.getByText("观察后备")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "重点" }));
    expect(screen.getByText("观察先锋")).toBeInTheDocument();
    expect(screen.queryByText("观察后备")).not.toBeInTheDocument();
  });

  it("keeps all candidates selected when the first snapshot contains only watch candidates", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(observationRanking("observation", "reserve"))}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("观察先锋")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "观察" })).toHaveAttribute("aria-selected", "false");
  });

  it("keeps all candidates selected when the observation snapshot has priority candidates", async () => {
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(observationRanking("observation", "core"))}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    expect(await screen.findByText("观察先锋")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "重点" })).toHaveAttribute("aria-selected", "false");
  });

  it("preserves the user's priority filter within the same snapshot stage", async () => {
    vi.useFakeTimers();
    const firstSnapshot = observationRanking("observation", "reserve");
    const nextSnapshot = {
      ...firstSnapshot,
      updated_at: "2026-08-03T15:10:00+08:00",
    };
    const loadAuction = vi.fn()
      .mockResolvedValueOnce(firstSnapshot)
      .mockResolvedValueOnce(nextSnapshot);
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "重点" }));
    expect(screen.getByRole("tab", { name: "重点" })).toHaveAttribute("aria-selected", "true");

    await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
    expect(loadAuction).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("tab", { name: "重点" })).toHaveAttribute("aria-selected", "true");
  });

  it("uses score, latest change, yesterday pattern and risk on closed mobile cards", async () => {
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
        loadAuction={vi.fn().mockResolvedValue(observationRanking())}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const card = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(within(card).getByText("观察分")).toBeInTheDocument();
    expect(within(card).getByText("当前涨跌")).toBeInTheDocument();
    expect(within(card).getByText("+4.24%")).toBeInTheDocument();
    expect(within(card).getByText("昨日板型")).toBeInTheDocument();
    expect(within(card).getByText("2天2板")).toBeInTheDocument();
    expect(within(card).getByText("风险提示")).toBeInTheDocument();
    expect(within(card).queryByText("题材")).not.toBeInTheDocument();
    expect(within(card).queryByText("光模块")).not.toBeInTheDocument();
    expect(within(card).queryByText("龙虎榜")).not.toBeInTheDocument();
    expect(within(card).queryByText("未上榜")).not.toBeInTheDocument();

    const primaryRule = lastCssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-primary > div');
    const metaRule = lastCssRule('.mobile-ranking-list[data-variant="auction"] .mobile-ranking-meta > span:not(.mobile-ranking-alert)');
    expect(primaryRule).toContain("justify-items: start");
    expect(metaRule).toContain("justify-items: start");
  });

  it("shows preview quotes and routes observation rows to observation detail", async () => {
    const loadObservationDetail = vi.fn().mockResolvedValue({ observation });
    const loadDetail = vi.fn().mockResolvedValue({
      signal: ranking.data.rows[0].signal,
      execution_events: [],
      outcome: null,
    });
    render(
      <AuctionBoardPage
        loadAuction={vi.fn().mockResolvedValue(observationRanking("preview"))}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
        loadDetail={loadDetail}
        loadObservationDetail={loadObservationDetail}
      />,
    );

    expect(await screen.findByRole("heading", { name: "竞价预览" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "当前报价" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "预览排序" })).toBeInTheDocument();
    expect(screen.queryByText("正式触发")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByText("观察先锋"));
    expect(await screen.findByText(/观察池详情/)).toBeInTheDocument();
    expect(loadObservationDetail).toHaveBeenCalledWith("600001", expect.any(Object));
    expect(loadDetail).not.toHaveBeenCalled();
  });

  it("keeps quote and preview change in the mobile preview card", async () => {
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
        loadAuction={vi.fn().mockResolvedValue(observationRanking("preview"))}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    const card = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(within(card).getByText("当前报价")).toBeInTheDocument();
    expect(within(card).getByText("预览涨跌")).toBeInTheDocument();
    expect(within(card).getByText("12.16")).toBeInTheDocument();
    expect(within(card).getByText("+3.05%")).toBeInTheDocument();
  });

  it("switches observation rows to preview rows when the next poll changes stage", async () => {
    vi.useFakeTimers();
    const loadAuction = vi.fn()
      .mockResolvedValueOnce(observationRanking())
      .mockResolvedValueOnce(observationRanking("preview"));
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole("heading", { name: "次日观察" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "当前报价" })).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
    expect(screen.getByRole("heading", { name: "竞价预览" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "当前报价" })).toBeInTheDocument();
  });

  it("keeps the unified candidate view when polling enters a reserve-only preview stage", async () => {
    vi.useFakeTimers();
    const loadAuction = vi.fn()
      .mockResolvedValueOnce(observationRanking("observation", "core"))
      .mockResolvedValueOnce(observationRanking("preview", "reserve"));
    render(
      <AuctionBoardPage
        loadAuction={loadAuction}
        loadPerformance={vi.fn().mockResolvedValue(performance)}
      />,
    );

    await act(async () => { await Promise.resolve(); });
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");

    await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
    expect(screen.getByRole("heading", { name: "竞价预览" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("观察先锋")).toBeInTheDocument();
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
    const loadAuction = vi.fn()
      .mockReturnValueOnce(new Promise<AuctionRankingPayload>((resolve) => {
        resolvePoll = resolve;
      }))
      .mockResolvedValueOnce(ranking);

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
