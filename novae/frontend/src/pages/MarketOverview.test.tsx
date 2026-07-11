import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { MarketOverviewPayload } from "../lib/api";
import { MarketOverview } from "./MarketOverview";

const completePayload: MarketOverviewPayload = {
  meta: {
    source: "tencent+eastmoney",
    as_of: "2026-07-10T07:00:00Z",
    trade_date: "2026-07-10",
    market_phase: "after_close",
    cache_state: "fresh",
    warnings: [],
  },
  data_mode: "official_close",
  indices: [
    {
      code: "000001",
      exchange: "SH",
      name: "上证指数",
      price: 3996.16,
      pct: -1.0,
      volume: 420000000,
      amount: 680000000000,
      turnover: null,
      timestamp: "2026-07-10T15:00:03+08:00",
    },
  ],
  industries: [
    {
      rank: 1,
      kind: "industry",
      code: "BK1036",
      name: "半导体",
      pct: 2.3,
      up_count: 45,
      down_count: 8,
      leader: "中芯国际",
      leader_pct: 6.2,
    },
  ],
  concepts: [
    {
      rank: 1,
      kind: "concept",
      code: "BK0800",
      name: "人工智能",
      pct: 1.8,
      up_count: 62,
      down_count: 20,
      leader: "寒武纪",
      leader_pct: 8.1,
    },
  ],
  sentiment: {
    trade_date: "2026-07-10",
    limit_up_count: 48,
    broken_limit_count: 12,
    limit_down_count: 6,
    break_rate: 20,
    max_streak: 5,
    streak_ladder: { "2": 8, "3": 4, "5": 1 },
  },
  sections: {
    indices: "fresh",
    industries: "fresh",
    concepts: "fresh",
    sentiment: "fresh",
  },
};


describe("MarketOverview", () => {
  it("shows a loading state while the first request is pending", () => {
    const loader = vi.fn(() => new Promise<MarketOverviewPayload>(() => undefined));

    render(<MarketOverview loadOverview={loader} refreshIntervalMs={60_000} />);

    expect(
      screen.getByRole("status", { name: "正在加载市场数据" }),
    ).toBeInTheDocument();
  });

  it("renders successful index, board and sentiment data", async () => {
    const loader = vi.fn().mockResolvedValue(completePayload);

    render(<MarketOverview loadOverview={loader} refreshIntervalMs={60_000} />);

    expect(await screen.findByText("上证指数")).toBeInTheDocument();
    expect(screen.getByText("3,996.16")).toBeInTheDocument();
    expect(screen.getByText("半导体")).toBeInTheDocument();
    expect(screen.getByText("市场情绪")).toBeInTheDocument();
    expect(screen.getByText("当日收盘")).toBeInTheDocument();
  });

  it("keeps available sections visible when some sources fail", async () => {
    const partial: MarketOverviewPayload = {
      ...completePayload,
      meta: {
        ...completePayload.meta,
        cache_state: "stale",
        warnings: ["concepts: upstream unavailable"],
      },
      concepts: [],
      sentiment: null,
      sections: {
        ...completePayload.sections,
        concepts: "unavailable",
        sentiment: "unavailable",
      },
    };

    render(
      <MarketOverview
        loadOverview={vi.fn().mockResolvedValue(partial)}
        refreshIntervalMs={60_000}
      />,
    );

    expect(await screen.findByText("上证指数")).toBeInTheDocument();
    expect(screen.getByText("概念板块暂不可用")).toBeInTheDocument();
    expect(screen.getByText("市场情绪暂不可用")).toBeInTheDocument();
    expect(screen.getByText("部分数据可能已过期")).toBeInTheDocument();
  });

  it("shows a stale warning without hiding cached values", async () => {
    const stale: MarketOverviewPayload = {
      ...completePayload,
      meta: { ...completePayload.meta, cache_state: "stale" },
      sections: {
        indices: "stale",
        industries: "stale",
        concepts: "stale",
        sentiment: "stale",
      },
    };

    render(
      <MarketOverview
        loadOverview={vi.fn().mockResolvedValue(stale)}
        refreshIntervalMs={60_000}
      />,
    );

    expect(await screen.findByText("部分数据可能已过期")).toBeInTheDocument();
    expect(screen.getByText("半导体")).toBeInTheDocument();
  });

  it("sends a selected board to the realtime radar", async () => {
    const user = userEvent.setup();
    const onOpenRadar = vi.fn();
    render(
      <MarketOverview
        loadOverview={vi.fn().mockResolvedValue(completePayload)}
        onOpenRadar={onOpenRadar}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: "查看半导体并进入实时雷达" }),
    );

    expect(onOpenRadar).toHaveBeenCalledWith({
      kind: "industry",
      code: "BK1036",
      name: "半导体",
    });
  });
});
