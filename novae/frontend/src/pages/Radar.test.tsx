import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  LiveQuoteBatch,
  RadarReadResponse,
  SparklineBatch,
} from "../lib/api";
import { RadarPage } from "./Radar";

const response: RadarReadResponse = {
  data: {
    meta: {
      source: "cninfo+tencent+mootdx",
      as_of: "2026-07-10T15:00:00+08:00",
      trade_date: "2026-07-10",
      market_phase: "after_close",
      cache_state: "fresh",
      warnings: [],
    },
    score_version: "radar-v1.0.0",
    universe_count: 6212,
    eligible_count: 4118,
    candidate_count: 300,
    blocked_count: 2,
    data_quality: {
      dimensions: {
        momentum: { available_count: 2, total_count: 2, coverage_pct: 100, source: "tencent", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
        sector_strength: { available_count: 2, total_count: 2, coverage_pct: 100, source: "eastmoney-push2", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
        fund_flow: { available_count: 1, total_count: 2, coverage_pct: 50, source: "eastmoney-push2", as_of: "2026-07-10T15:00:00+08:00", degraded: true, reason: "1 只股票缺少该维度" },
        trend_structure: { available_count: 2, total_count: 2, coverage_pct: 100, source: "mootdx", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
        historical_performance: { available_count: 2, total_count: 2, coverage_pct: 100, source: "mootdx", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
        catalyst: { available_count: 2, total_count: 2, coverage_pct: 100, source: "cninfo", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
        liquidity: { available_count: 2, total_count: 2, coverage_pct: 100, source: "tencent", as_of: "2026-07-10T15:00:00+08:00", degraded: false, reason: null },
      },
      complete_dimensions: ["momentum", "sector_strength", "trend_structure", "historical_performance", "catalyst", "liquidity"],
      missing_dimensions: ["fund_flow"],
      stale_dimensions: [],
    },
    rows: [
      {
        rank: 1,
        code: "600001",
        exchange: "SH",
        name: "甲公司",
        score: 58,
        opportunity: {
          base_value_score: 58,
          intraday_opportunity_score: 63,
          intraday_adjustment: 5,
          current_opportunity_score: 63,
          intraday_coverage_pct: 100,
        },
        confidence: 72,
        timing_score: null,
        risk_gate: "caution",
        risk_flags: ["风险数据未完整核验"],
        risk_data_complete: false,
        dimension_scores: { momentum: 70 },
        contributions: { momentum: 14 },
        missing_dimensions: ["fund_flow"],
        quote: {
          code: "600001",
          exchange: "SH",
          name: "甲公司",
          price: 12,
          pct: 2,
          volume: null,
          amount: 500000000,
          turnover: 2,
          market_cap: 10000000000,
          timestamp: "2026-07-10T15:00:00+08:00",
        },
        sector: "半导体",
        catalyst_labels: [],
        historical: {
          sample_count: 12,
          win_rate_1d: null,
          win_rate_3d: null,
          win_rate_5d: null,
          avg_return_1d: null,
          avg_return_3d: null,
          avg_return_5d: null,
          note: "样本不足",
        },
        technical: null,
        entry_plan: {
          state: "wait_confirmation",
          entry_low: null,
          entry_high: null,
          target_low: null,
          target_high: null,
          stop_loss: null,
          risk_reward_ratio: null,
          trigger: "等待确认",
          rationale: "趋势尚未确认",
        },
        rank_change: 2,
        dragon_tiger: null,
        unlock: null,
        announcements: [],
      },
      {
        rank: 2,
        code: "000001",
        exchange: "SZ",
        name: "乙公司",
        score: 48,
        opportunity: {
          base_value_score: 48,
          intraday_opportunity_score: 56,
          intraday_adjustment: 8,
          current_opportunity_score: 56,
          intraday_coverage_pct: 100,
        },
        confidence: 80,
        timing_score: 78.4,
        risk_gate: "passed",
        risk_flags: [],
        risk_data_complete: true,
        dimension_scores: { momentum: 50 },
        contributions: { momentum: 10 },
        missing_dimensions: [],
        quote: {
          code: "000001",
          exchange: "SZ",
          name: "乙公司",
          price: 10,
          pct: -1,
          volume: null,
          amount: 400000000,
          turnover: 1.5,
          market_cap: 50000000000,
          timestamp: "2026-07-10T15:00:00+08:00",
        },
        sector: "银行",
        catalyst_labels: [],
        historical: {
          sample_count: 40,
          win_rate_1d: 55,
          win_rate_3d: 60,
          win_rate_5d: 62,
          avg_return_1d: 1,
          avg_return_3d: 2,
          avg_return_5d: 3,
          note: "历史统计",
        },
        technical: null,
        entry_plan: {
          state: "ready",
          entry_low: 9.8,
          entry_high: 10.1,
          target_low: 10.8,
          target_high: 11.4,
          stop_loss: 9.5,
          risk_reward_ratio: 1.72,
          trigger: "放量确认",
          rationale: "趋势完整",
        },
        rank_change: -1,
        dragon_tiger: null,
        unlock: null,
        announcements: [],
      },
    ],
  },
  refresh_job: null,
  message: null,
};

const emptyQuotes: LiveQuoteBatch = {
  meta: response.data!.meta,
  requested_count: 0,
  quotes: [],
  missing_symbols: [],
};

const emptySparklines: SparklineBatch = {
  meta: response.data!.meta,
  requested_count: 0,
  series: [],
  missing_symbols: [],
};

const originalMatchMedia = window.matchMedia;

function useMobileViewport() {
  const mediaQuery = {
    media: "(max-width: 767px)",
    matches: true,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => true,
  } as MediaQueryList;
  window.matchMedia = () => mediaQuery;
}

afterEach(() => {
  window.matchMedia = originalMatchMedia;
  window.history.replaceState({}, "", "/?view=radar");
});

describe("RadarPage", () => {
  it("opens the gated closed-stage preview directly in auction mode", async () => {
    window.history.replaceState({}, "", "/?view=radar&auction_demo=closed");
    window.localStorage.setItem("novae.radar.mode.v1", "trend");

    render(<RadarPage />);

    expect(await screen.findByRole("heading", { name: "收盘复盘" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "竞价打板" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("演示赢家")).toBeInTheDocument();
  });
  it("switches between trend and auction modes and remembers the selection", async () => {
    const user = userEvent.setup();
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        loadAuction={vi.fn().mockResolvedValue({
          data: {
            strategy_version: "auction-board-v1.0.0",
            phase: "closed",
            view_mode: "observation",
            target_trade_date: null,
            observation_rows: [],
            rows: [],
            warnings: [],
          },
          updated_at: null,
          phase: "closed",
          recommended_poll_ms: 300000,
          degraded: false,
          last_error: null,
        })}
        pollIntervalMs={600000}
      />,
    );

    const tabs = screen.getByRole("tablist", { name: "短线策略模式" });
    expect(within(tabs).getByRole("tab", { name: "趋势选股" })).toHaveAttribute("aria-selected", "true");
    await user.click(within(tabs).getByRole("tab", { name: "竞价打板" }));

    expect(await screen.findByRole("heading", { name: "次日观察" })).toBeInTheDocument();
    expect(window.localStorage.getItem("novae.radar.mode.v1")).toBe("auction");
  });

  it("keeps one decision score in the desktop table and moves secondary evidence to detail", async () => {
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByText("甲公司")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /机会分/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /基础价值分/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /确信度/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /胜率/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /资金分/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /风险闸门/ })).not.toBeInTheDocument();
    expect(screen.getByText("63.00")).toBeInTheDocument();
  });
  it("shows daily RSI state and a recent bull confirmation in the desktop table", async () => {
    const withSignals: RadarReadResponse = {
      ...response,
      data: response.data ? {
        ...response.data,
        rows: response.data.rows.map((row, index) => index === 0 ? {
          ...row,
          technical: {
            ma5: 12,
            ma10: 11.8,
            ma20: 11.5,
            atr14: 0.4,
            rsi14: 48,
            rsi_state: "pullback" as const,
            bull_confirmation_sessions_ago: 2,
            trend_state: "bull" as const,
            support: 11,
            resistance: 13,
            trend_score: 80,
          },
        } : row),
      } : null,
    };
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(withSignals)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByRole("columnheader", { name: "RSI指标状态" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "多头确认" })).toBeInTheDocument();
    expect(screen.getByText("健康回踩")).toBeInTheDocument();
    expect(screen.getByText("近3日确认")).toBeInTheDocument();
  });
  it("sorts by the current opportunity score in both directions", async () => {
    const user = userEvent.setup();
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    await screen.findByText("甲公司");
    const opportunitySort = screen.getByRole("button", { name: /机会分/ });
    const rowIndex = (name: string) => screen.getAllByRole("row")
      .findIndex((row) => row.textContent?.includes(name));

    await user.click(opportunitySort);
    await waitFor(() => expect(rowIndex("甲公司")).toBeLessThan(rowIndex("乙公司")));

    await user.click(opportunitySort);
    await waitFor(() => expect(rowIndex("乙公司")).toBeLessThan(rowIndex("甲公司")));
  });

  it("filters by risk without showing secondary evidence in the table", async () => {
    const user = userEvent.setup();
    const quoteLoader = vi.fn().mockResolvedValue(emptyQuotes);
    const sparklineLoader = vi.fn().mockResolvedValue(emptySparklines);
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={quoteLoader}
        loadSparklines={sparklineLoader}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByText("甲公司")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "关注 甲公司" })).toBeInTheDocument();
    expect(screen.queryByText("样本不足")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(quoteLoader).not.toHaveBeenCalled();
      expect(sparklineLoader).toHaveBeenCalledTimes(1);
    });

    await user.selectOptions(screen.getByLabelText("风险状态"), "passed");

    expect(screen.queryByText("甲公司")).not.toBeInTheDocument();
    expect(screen.getByText("乙公司")).toBeInTheDocument();
  });

  it("keeps backend quality metadata out of the radar workspace", async () => {
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByText("甲公司")).toBeInTheDocument();
    expect(screen.queryByText("数据质量 6/7")).not.toBeInTheDocument();
    expect(screen.queryByText("部分维度缺失或使用降级数据")).not.toBeInTheDocument();
  });

  it("places mobile search, filters, and sorting before a compact stock card", async () => {
    const user = userEvent.setup();
    useMobileViewport();
    const { container } = render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    const firstCard = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    const toolbar = screen.getByLabelText("榜单筛选工具栏");
    const search = within(toolbar).getByRole("searchbox", { name: "搜索股票" });
    const filter = within(toolbar).getByRole("button", { name: "打开筛选" });
    const sort = within(toolbar).getByRole("button", { name: "打开排序" });

    expect(search.compareDocumentPosition(filter) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(filter.compareDocumentPosition(sort) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(sort.compareDocumentPosition(firstCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelector(".mobile-ranking-controls")).not.toBeInTheDocument();
    expect(Array.from(firstCard.querySelectorAll(".mobile-ranking-primary dt"), (term) => term.textContent)).toEqual([
      "短线分",
      "价格 / 涨跌",
      "操作建议",
    ]);
    expect(within(firstCard).getByText("板块")).toBeInTheDocument();
    expect(within(firstCard).getByText("半导体")).toBeInTheDocument();
    expect(within(firstCard).queryByText("盘中时机")).not.toBeInTheDocument();
    expect(within(firstCard).queryByText("风险闸门")).not.toBeInTheDocument();

    const firstIdentity = within(firstCard).getByText("甲公司").closest(".stock-name-line");
    expect(firstIdentity).toHaveTextContent("甲公司SH · 600001");
    expect(within(firstCard).getByText("12.00").closest(".price-cell"))
      .toHaveTextContent("12.00+2.00%");
    expect(within(firstCard).getByText("63.00")).toBeInTheDocument();
    const watchButton = within(firstCard).getByRole("button", { name: "关注 甲公司" });
    await user.click(watchButton);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    const viewport = container.querySelector<HTMLElement>(".mobile-ranking-viewport");
    expect(viewport).not.toBeNull();
    Object.defineProperty(viewport!, "scrollTop", { configurable: true, value: 48 });
    fireEvent.scroll(viewport!);
    expect(container.querySelector(".ranking-page")).toHaveAttribute("data-list-scrolled", "true");

    Object.defineProperty(viewport!, "scrollTop", { configurable: true, value: 0 });
    fireEvent.scroll(viewport!);
    expect(container.querySelector(".ranking-page")).toHaveAttribute("data-list-scrolled", "false");
    await new Promise((resolve) => window.setTimeout(resolve, 200));
  });

  it("filters the radar by entry state", async () => {
    const user = userEvent.setup();
    render(
      <RadarPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByText("甲公司")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("操作建议"), "ready");

    expect(screen.queryByText("甲公司")).not.toBeInTheDocument();
    expect(screen.getByText("乙公司")).toBeInTheDocument();
  });
});
