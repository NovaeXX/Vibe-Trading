import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WatchlistProvider } from "../components/watchlist/WatchlistContext";
import type {
  GlobalObservationPayload,
  IndustryIndexDetail,
  ServerWatchlist,
} from "../lib/api";
import { MarketOverview } from "./MarketOverview";


const snapshot: GlobalObservationPayload = {
  generated_at: "2026-07-15T02:00:00Z",
  macro_factors: [
    {
      id: "brent",
      name: "布伦特原油",
      value: 85.01,
      change_pct: 2.05,
      unit: "美元/桶",
      stamp: {
        source: "FRED DCOILBRENTEU",
        as_of: "2026-07-14T00:00:00Z",
        availability: "delayed",
        delay_minutes: 1560,
        message: "FRED 日频宏观数据",
      },
    },
  ],
  global_industries: [
    {
      id: "ai-compute",
      name: "AI算力",
      value: 1019.9,
      change_pct: 1.99,
      unit: "点",
      stamp: {
        source: "novae_basket",
        as_of: "2026-07-15T02:00:00Z",
        availability: "live",
        delay_minutes: 0,
        message: "NOVAE 篮子指数",
      },
      category: "全球产业",
      method: "novae_basket",
      markets: ["US", "A"],
      coverage_pct: 100,
      missing_markets: [],
      market_summaries: [
        {
          id: "ai-compute:A",
          name: "AI算力",
          value: 1040,
          change_pct: 4,
          unit: "点",
          market: "A",
          method: "novae_basket",
          coverage_pct: 100,
          stamp: {
            source: "novae_basket:tencent",
            as_of: "2026-07-15T02:00:00Z",
            availability: "live",
            delay_minutes: 0,
            message: null,
          },
        },
      ],
    },
  ],
  ai_chain_index: {
    id: "ai-chain",
    name: "AI 产业链综合",
    value: 1022,
    change_pct: 2.2,
    unit: "点",
    stamp: {
      source: "novae_ai_chain",
      as_of: "2026-07-15T02:00:00Z",
      availability: "live",
      delay_minutes: 0,
      message: "八类产业等权，类内子指数等权",
    },
    category: "AI 产业链",
    method: "novae_basket",
    markets: ["US", "A"],
    coverage_pct: 100,
    missing_markets: [],
    market_summaries: [
      {
        id: "ai-chain:A",
        name: "AI 产业链综合",
        value: 1030,
        change_pct: 3,
        unit: "点",
        market: "A",
        method: "novae_basket",
        coverage_pct: 100,
        stamp: {
          source: "novae_ai_chain",
          as_of: "2026-07-15T02:00:00Z",
          availability: "live",
          delay_minutes: 0,
          message: null,
        },
      },
    ],
  },
  ai_categories: [
    {
      id: "interconnect",
      name: "高速互联",
      industries: [
        {
          id: "cpo",
          name: "CPO / 光模块",
          value: 1031,
          change_pct: 3.1,
          unit: "点",
          stamp: {
            source: "novae_basket",
            as_of: "2026-07-15T02:00:00Z",
            availability: "live",
            delay_minutes: 0,
            message: "NOVAE 篮子指数",
          },
          category: "高速互联",
          method: "novae_basket",
          markets: ["US", "A"],
          coverage_pct: 100,
          missing_markets: [],
          market_summaries: [
            {
              id: "cpo:A",
              name: "CPO / 光模块",
              value: 1042,
              change_pct: 4.2,
              unit: "点",
              market: "A",
              method: "novae_basket",
              coverage_pct: 100,
              stamp: {
                source: "novae_basket:tencent",
                as_of: "2026-07-15T02:00:00Z",
                availability: "live",
                delay_minutes: 0,
                message: null,
              },
            },
          ],
        },
      ],
    },
  ],
  warnings: [],
};

const cpoDetail: IndustryIndexDetail = {
  summary: snapshot.ai_categories[0].industries[0],
  constituents: [
    {
      instrument: { market: "US", symbol: "COHR" },
      name: "Coherent",
      role: "core",
      price: 92.2,
      change_pct: 1.4,
      weight: 0.15,
      stamp: {
        source: "alpaca_iex",
        as_of: "2026-07-15T02:00:00Z",
        availability: "live",
        delay_minutes: 0,
        message: null,
      },
    },
    {
      instrument: { market: "A", symbol: "300308" },
      name: "中际旭创",
      role: "core",
      price: 156.2,
      change_pct: 2.1,
      weight: 0.15,
      stamp: {
        source: "tencent",
        as_of: "2026-07-15T02:00:00Z",
        availability: "live",
        delay_minutes: 0,
        message: null,
      },
    },
  ],
};

const emptyServerWatchlist: ServerWatchlist = {
  market: "A",
  name: "默认自选",
  items: [],
};


describe("MarketOverview", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem("novae.observation.market", "ALL");
  });

  it("shows a themed loading state while the first request is pending", () => {
    const loader = vi.fn(() => new Promise<GlobalObservationPayload>(() => undefined));

    render(<MarketOverview loadObservation={loader} refreshIntervalMs={60_000} />);

    expect(
      screen.getByRole("status", { name: "正在加载全球市场数据" }),
    ).toBeInTheDocument();
    expect(screen.getByText("NOVAE 正在巡视数据")).toBeInTheDocument();
  });

  it("opens the existing daily report from the market heading", async () => {
    const user = userEvent.setup();
    const onOpenDailyReport = vi.fn();

    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        onOpenDailyReport={onOpenDailyReport}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(screen.getByRole("button", { name: "打开每日日报" }));
    expect(onOpenDailyReport).toHaveBeenCalledOnce();
  });

  it("defaults to global macro factors followed by global industries", async () => {
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    expect(await screen.findByText("全球宏观因子")).toBeInTheDocument();
    expect(screen.getByText("布伦特原油")).toBeInTheDocument();
    expect(screen.getByText("全球产业数据")).toBeInTheDocument();
    expect(screen.getByText("AI算力")).toBeInTheDocument();
    expect(screen.getByText("龙头")).toBeInTheDocument();
    expect(screen.queryByText("设备现货价格")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "全球市场" })).toHaveAttribute("aria-selected", "true");
  });

  it("shows the eight-category AI chain structure without absent markets", async () => {
    const user = userEvent.setup();
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(await screen.findByRole("tab", { name: "AI 产业链" }));

    expect(screen.getByText("AI 产业链综合")).toBeInTheDocument();
    expect(screen.getByText("CPO / 光模块")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "A股" })).toBeInTheDocument();
    expect(screen.queryByText("覆盖 100%")).not.toBeInTheDocument();
    expect(screen.queryByText("NOVAE 指数")).not.toBeInTheDocument();
  });

  it("uses underlined market tabs and keeps projected AI categories interactive", async () => {
    const user = userEvent.setup();
    const industryLoader = vi.fn().mockResolvedValue(cpoDetail);
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        loadIndustry={industryLoader}
        refreshIntervalMs={60_000}
      />,
    );

    const marketTabs = await screen.findByRole("tablist", { name: "观察市场" });
    expect(marketTabs).toHaveClass("observation-market-tabs", "is-underlined");

    await user.click(screen.getByRole("tab", { name: "AI 产业链" }));
    expect(
      screen.queryByRole("navigation", { name: "AI 产业链分类" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "高速互联" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "A股" }));
    expect(screen.getByText("+4.20%")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "查看 CPO / 光模块 成分股" }),
    );
    expect(industryLoader).toHaveBeenCalledWith(
      "cpo",
      "高速互联",
      expect.objectContaining({ force: false }),
    );
  });

  it("labels configured official indices separately from leader baskets", async () => {
    const officialSnapshot: GlobalObservationPayload = {
      ...snapshot,
      global_industries: [
        {
          ...snapshot.global_industries[0],
          id: "official-tech",
          name: "美股科技板块",
          method: "official",
          stamp: {
            ...snapshot.global_industries[0].stamp,
            source: "official-index",
          },
        },
      ],
    };

    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(officialSnapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    expect(await screen.findByText("板块指数")).toBeInTheDocument();
    expect(screen.queryByText("龙头")).not.toBeInTheDocument();
  });

  it("labels a single-market basket fallback as an index", async () => {
    const user = userEvent.setup();
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(await screen.findByRole("tab", { name: "A股" }));

    expect(screen.getByRole("tab", { name: "A股" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("指数")).toBeInTheDocument();
    expect(screen.queryByText("龙头")).not.toBeInTheDocument();
  });

  it("discloses changing coverage only when a basket is below full coverage", async () => {
    const user = userEvent.setup();
    const partialDetail: IndustryIndexDetail = {
      summary: {
        ...cpoDetail.summary,
        coverage_pct: 75,
      },
      constituents: [],
    };
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        loadIndustry={vi.fn().mockResolvedValue(partialDetail)}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(await screen.findByRole("tab", { name: "AI 产业链" }));
    await user.click(screen.getByRole("button", { name: "查看 CPO / 光模块 成分股" }));

    expect(await screen.findByText("覆盖 75%")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "查看有效覆盖率说明" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("成功取得行情的成分权重");
  });

  it("persists market selection and renders the independently calculated market value", async () => {
    const user = userEvent.setup();
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(await screen.findByRole("tab", { name: "A股" }));

    expect(screen.getByText("+4.00%")).toBeInTheDocument();
    expect(window.localStorage.getItem("novae.observation.market")).toBe("A");
  });

  it("shows a useful empty state when the selected market has no AI constituents", async () => {
    const user = userEvent.setup();
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    await user.click(await screen.findByRole("tab", { name: "AI 产业链" }));
    await user.click(screen.getByRole("tab", { name: "日股" }));

    expect(screen.getByText("日股暂无可展示的产业指数")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "刷新市场数据" })).toBeInTheDocument();
  });

  it("loads an industry detail and lets the user add a constituent to watchlist", async () => {
    const user = userEvent.setup();
    const industryLoader = vi.fn().mockResolvedValue(cpoDetail);
    const add = vi.fn().mockResolvedValue({
      market: "A",
      symbol: "300308",
      name: "中际旭创",
      added_at: "2026-07-15T02:00:00Z",
    });
    render(
      <WatchlistProvider
        api={{
          read: vi.fn().mockResolvedValue(emptyServerWatchlist),
          add,
          remove: vi.fn().mockResolvedValue(undefined),
        }}
      >
        <MarketOverview
          loadObservation={vi.fn().mockResolvedValue(snapshot)}
          loadIndustry={industryLoader}
          refreshIntervalMs={60_000}
        />
      </WatchlistProvider>,
    );

    await user.click(await screen.findByRole("tab", { name: "AI 产业链" }));
    await user.click(screen.getByRole("button", { name: "查看 CPO / 光模块 成分股" }));

    expect(await screen.findByText("中际旭创")).toBeInTheDocument();
    expect(screen.queryByText("覆盖 100%")).not.toBeInTheDocument();
    expect(industryLoader).toHaveBeenCalledWith(
      "cpo",
      "高速互联",
      expect.objectContaining({ force: false }),
    );
    await user.click(screen.getByRole("button", { name: "关注 中际旭创" }));
    expect(screen.getByRole("button", { name: "取消关注 中际旭创" })).toBeInTheDocument();
    await waitFor(() => expect(add).toHaveBeenCalledWith({ market: "A", symbol: "300308", name: "中际旭创" }));
  });

  it("puts calculation and source details behind an info control", async () => {
    const user = userEvent.setup();
    render(
      <MarketOverview
        loadObservation={vi.fn().mockResolvedValue(snapshot)}
        refreshIntervalMs={60_000}
      />,
    );

    const info = await screen.findByRole("button", { name: "查看全球产业数据的计算方法和来源" });
    await user.click(info);

    expect(screen.getByRole("tooltip")).toHaveTextContent("市场权重");
  });

  it("sends a force refresh only when the user clicks refresh", async () => {
    const user = userEvent.setup();
    const loader = vi.fn().mockResolvedValue(snapshot);
    render(<MarketOverview loadObservation={loader} refreshIntervalMs={60_000} />);

    await screen.findByText("全球宏观因子");
    await user.click(screen.getByRole("button", { name: "刷新全球市场数据" }));

    await waitFor(() => expect(loader).toHaveBeenLastCalledWith(expect.objectContaining({ force: true })));
  });
});
