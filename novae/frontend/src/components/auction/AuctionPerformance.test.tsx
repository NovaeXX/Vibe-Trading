import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AuctionPerformancePayload } from "../../lib/api";
import { AuctionPerformance } from "./AuctionPerformance";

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
  open_trade_count: 1,
  trade_win_rate: 50,
  average_trade_return: 1.2,
  trade_maximum_drawdown_pct: 3.4,
};

describe("AuctionPerformance", () => {
  it("shows a provisional strategy win rate with its sample progress", async () => {
    render(<AuctionPerformance loadPerformance={vi.fn().mockResolvedValue(accumulating)} />);

    expect(await screen.findByText("样本积累中")).toBeInTheDocument();
    expect(screen.getByText("2 / 30")).toBeInTheDocument();
    expect(screen.getByText("6 / 10")).toBeInTheDocument();
    expect(screen.queryByText(/个股.*胜率/)).not.toBeInTheDocument();
    expect(screen.getByText("模拟交易胜率")).toBeInTheDocument();
    expect(screen.getByText("50.00%")).toBeInTheDocument();
    expect(screen.getByText("持仓中")).toBeInTheDocument();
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
    expect(screen.getByText("平均交易收益")).toBeInTheDocument();
    expect(screen.getByText("1.20%")).toBeInTheDocument();
    expect(screen.getByText("执行覆盖率")).toBeInTheDocument();
    expect(screen.getByText("模拟最大回撤")).toBeInTheDocument();
    expect(screen.getByText("3.40%")).toBeInTheDocument();
    expect(screen.getByText("55.20%")).toBeInTheDocument();
    expect(screen.getByText("策略整体表现")).toBeInTheDocument();
  });
});
