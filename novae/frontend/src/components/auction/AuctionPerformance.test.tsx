import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AuctionPerformancePayload, AuctionSimulatedTrade } from "../../lib/api";
import { AuctionPerformance } from "./AuctionPerformance";

const openTrade: AuctionSimulatedTrade = {
  id: "trade-open",
  signal_id: "signal-open",
  strategy_version: "auction-board-v0.9.0",
  code: "600001",
  exchange: "SH",
  name: "竞价先锋",
  state: "open",
  entry_timestamp: "2026-08-10T09:30:00+08:00",
  entry_price: 12.3,
  highest_price: 12.8,
  weakness_confirmations: 0,
  pending_exit_reason: null,
  exit_timestamp: null,
  exit_price: null,
  exit_reason: null,
  return_pct: null,
  mark_price: 12.8,
  mark_return_pct: 4.07,
  mark_timestamp: "2026-08-11T15:00:00+08:00",
  holding_trade_days: 1,
  last_evaluated_at: "2026-08-11T15:00:00+08:00",
  created_at: "2026-08-10T09:30:01+08:00",
  updated_at: "2026-08-11T15:00:00+08:00",
};

const closedTrade: AuctionSimulatedTrade = {
  ...openTrade,
  id: "trade-closed",
  signal_id: "signal-closed",
  code: "600002",
  name: "竞价已卖出",
  state: "closed",
  exit_timestamp: "2026-08-11T14:55:00+08:00",
  exit_price: 13.1,
  exit_reason: "趋势转弱",
  return_pct: 6.5,
};

const accumulating: AuctionPerformancePayload = {
  strategy_version: "auction-board-v1.0.0",
  formal_signal_count: 18,
  triggered_signal_count: 8,
  execution_sample_count: 12,
  baseline_sample_count: 15,
  covered_trade_days: 6,
  ready: false,
  minimum_samples: 30,
  minimum_trade_days: 10,
  win_rate_1d: 58.33,
  win_rate_3d: null,
  win_rate_5d: null,
  baseline_win_rate_1d: null,
  average_return_1d: 1.25,
  median_return_1d: null,
  average_return_3d: null,
  average_return_5d: null,
  average_max_favorable_1d: null,
  average_max_adverse_1d: null,
  daily_equal_weight_win_rate: null,
  next_day_limit_up_rate: null,
  execution_coverage_pct: null,
  cancel_count: 2,
  untradeable_count: 1,
  missed_opportunity_rate: null,
  maximum_drawdown_pct: null,
  completed_trade_count: 2,
  closed_trades: [closedTrade],
  open_trade_count: 1,
  open_trades: [openTrade],
  trade_win_rate: 50,
  average_trade_return: 1.2,
  average_open_return: 4.07,
  trade_maximum_drawdown_pct: 3.4,
};

describe("AuctionPerformance", () => {
  it("opens current holdings and sold trade details from the compact metrics", async () => {
    const onOpenHoldings = vi.fn();
    const onOpenSold = vi.fn();

    render(
      <AuctionPerformance
        loadPerformance={vi.fn().mockResolvedValue(accumulating)}
        onOpenHoldings={onOpenHoldings}
        onOpenSold={onOpenSold}
      />,
    );

    const holdingsButton = await screen.findByRole("button", {
      name: "查看持仓中的 1 只股票",
    });
    expect(screen.getByText("已卖出")).toBeInTheDocument();
    expect(screen.queryByText("已完成")).not.toBeInTheDocument();

    fireEvent.click(holdingsButton);
    expect(onOpenHoldings).toHaveBeenCalledWith(accumulating.open_trades);

    fireEvent.click(screen.getByRole("button", { name: "查看已卖出的 2 笔交易" }));
    expect(onOpenSold).toHaveBeenCalledWith(accumulating.closed_trades);
  });
  it("keeps only the four decision metrics on the card and moves sample progress into info", async () => {
    render(<AuctionPerformance loadPerformance={vi.fn().mockResolvedValue(accumulating)} />);

    expect(await screen.findByText("胜率分析")).toBeInTheDocument();
    expect(screen.queryByText("2 / 30")).not.toBeInTheDocument();
    expect(screen.queryByText("6 / 10")).not.toBeInTheDocument();
    expect(screen.queryByText(/个股.*胜率/)).not.toBeInTheDocument();
    expect(screen.getByText("模拟交易胜率")).toBeInTheDocument();
    expect(screen.getByText("50.00%")).toBeInTheDocument();
    expect(screen.getByText("模拟平均收益")).toBeInTheDocument();
    expect(screen.getByText("持仓中")).toBeInTheDocument();
    expect(screen.getByText("已卖出")).toBeInTheDocument();
    expect(screen.queryByText("全部持仓浮动收益")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "查看策略统计口径" }));
    expect(screen.getByText("2 / 30")).toBeInTheDocument();
    expect(screen.getByText("6 / 10")).toBeInTheDocument();
  });

  it("reveals the strategy win rate only after the sample threshold", async () => {
    const ready = {
      ...accumulating,
      ready: true,
      win_rate_1d: 58.33,
      win_rate_3d: 61.1,
      win_rate_5d: 64.2,
      baseline_win_rate_1d: 51.2,
      daily_equal_weight_win_rate: 55.2,
      execution_coverage_pct: 72.5,
      maximum_drawdown_pct: -8.4,
    };
    render(<AuctionPerformance loadPerformance={vi.fn().mockResolvedValue(ready)} />);

    expect(await screen.findByText("模拟交易胜率")).toBeInTheDocument();
    expect(await screen.findByText("50.00%")).toBeInTheDocument();
    expect(screen.getByText("模拟平均收益")).toBeInTheDocument();
    expect(screen.getByText("1.20%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "查看策略统计口径" }));
    expect(screen.getByText("执行覆盖率")).toBeInTheDocument();
    expect(screen.getByText("模拟最大回撤")).toBeInTheDocument();
    expect(screen.getByText("3.40%")).toBeInTheDocument();
    expect(screen.getByText("55.20%")).toBeInTheDocument();
    expect(screen.getByText("胜率分析")).toBeInTheDocument();
  });

  it("shows a missing simulated average return as --", async () => {
    render(
      <AuctionPerformance
        loadPerformance={vi.fn().mockResolvedValue({
          ...accumulating,
          average_trade_return: null,
        })}
      />,
    );

    const label = await screen.findByText("模拟平均收益");
    expect(within(label.parentElement!).getByText("--")).toBeInTheDocument();
  });
});
