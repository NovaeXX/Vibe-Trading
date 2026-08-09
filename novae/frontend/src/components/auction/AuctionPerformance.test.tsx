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
};

describe("AuctionPerformance", () => {
  it("shows a provisional strategy win rate with its sample progress", async () => {
    render(<AuctionPerformance loadPerformance={vi.fn().mockResolvedValue(accumulating)} />);

    expect(await screen.findByText("样本积累中")).toBeInTheDocument();
    expect(screen.getByText("12 / 30")).toBeInTheDocument();
    expect(screen.getByText("6 / 10")).toBeInTheDocument();
    expect(screen.queryByText(/个股.*胜率/)).not.toBeInTheDocument();
    expect(screen.getByText("试算胜率")).toBeInTheDocument();
    expect(screen.getByText("58.33%")).toBeInTheDocument();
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

    expect(await screen.findByText("策略执行胜率")).toBeInTheDocument();
    expect(await screen.findByText("58.33%")).toBeInTheDocument();
    expect(screen.getByText("正式信号基准")).toBeInTheDocument();
    expect(screen.getByText("51.20%")).toBeInTheDocument();
    expect(screen.getByText("T+3 正收益率")).toBeInTheDocument();
    expect(screen.getByText("执行覆盖率")).toBeInTheDocument();
    expect(screen.getByText("累计最大回撤")).toBeInTheDocument();
    expect(screen.getByText("55.20%")).toBeInTheDocument();
    expect(screen.getByText("策略整体表现")).toBeInTheDocument();
  });
});
