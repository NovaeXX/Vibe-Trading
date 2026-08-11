import { readFileSync } from "node:fs";

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { WatchlistProvider, type WatchlistSyncApi } from "../components/watchlist/WatchlistContext";
import {
  ApiError,
  type DecisionSnapshot,
  type DecisionSnapshotBatch,
  type LiveQuoteBatch,
  type PortfolioPositionsResponse,
  type SparklineBatch,
} from "../lib/api";
import { WatchlistPage } from "./Watchlist";

const meta = {
  source: "local",
  as_of: "2026-07-10T15:00:00+08:00",
  trade_date: "2026-07-10",
  market_phase: "after_close" as const,
  cache_state: "fresh" as const,
  warnings: [],
};

const offlineApi: WatchlistSyncApi = {
  read: vi.fn().mockRejectedValue(new Error("offline")),
  add: vi.fn().mockRejectedValue(new Error("offline")),
  remove: vi.fn().mockRejectedValue(new Error("offline")),
};

const quotes: LiveQuoteBatch = { meta, requested_count: 0, quotes: [], missing_symbols: [] };
const sparklines: SparklineBatch = { meta, requested_count: 0, series: [], missing_symbols: [] };
const stockQuote = {
  code: "600001",
  exchange: "SH",
  name: "甲公司",
  price: 12,
  pct: 2,
  volume: null,
  amount: null,
  turnover: null,
  timestamp: null,
};
const decisions: DecisionSnapshotBatch = {
  snapshots: [{
    code: "600001",
    exchange: "SH",
    name: "甲公司",
    sector: "半导体",
    quote: stockQuote,
    score: 74,
    dimension_scores: { trend_structure: 70, fund_flow: 82.5 },
    historical: {
      sample_count: 18,
      reliability: "provisional",
      minimum_required: 30,
      win_rate_1d: 55.6,
      win_rate_3d: 61.1,
      win_rate_5d: 66.7,
      avg_return_1d: 0.5,
      avg_return_3d: 1.2,
      avg_return_5d: 2.1,
      note: "试算样本",
    },
    confidence: 82,
    risk_gate: "passed",
    risk_flags: [],
    technical: {
      ma5: 12,
      ma10: 11.8,
      ma20: 11.5,
      atr14: 0.4,
      rsi14: 48,
      rsi_state: "pullback",
      bull_confirmation_sessions_ago: 1,
      trend_state: "bull",
      support: 11,
      resistance: 13,
      trend_score: 80,
    },
    entry_plan: {
      state: "ready",
      entry_low: 11.5,
      entry_high: 12,
      target_low: 13.5,
      target_high: 14,
      stop_loss: 10.8,
      risk_reward_ratio: 2,
      trigger: "放量站稳入场区间",
      rationale: "趋势和风险收益比满足条件",
    },
    generated_at: "2026-07-10T15:00:00+08:00",
    data_as_of: "2026-07-10T15:00:00+08:00",
    warnings: [],
  }],
  errors: {},
};
const styles = readFileSync("src/styles.css", "utf8");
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

describe("WatchlistPage", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem("novae:watchlist:v1", JSON.stringify([
      {
        code: "600001",
        exchange: "SH",
        name: "甲公司",
        addedAt: "2026-07-10T15:00:00+08:00",
        snapshot: {
          source: "radar",
          score: 72,
          confidence: 81,
          riskGate: "caution",
          sector: "半导体",
          fundFlow: 65,
          price: 12,
          pct: 2,
          marketCap: 10000000000,
        },
      },
    ]));
  });

  it("fills the workspace and removes a locally watched stock immediately", async () => {
    const user = userEvent.setup();
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    expect(await screen.findByText("甲公司")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "半导体" })).toBeInTheDocument();
    const nameLine = screen.getByText("甲公司").closest(".stock-name-line");
    expect(nameLine).toHaveClass("has-inline-code");
    expect(nameLine).toHaveTextContent("SH · 600001");

    await user.click(screen.getByRole("button", { name: "取消关注 甲公司" }));

    expect(screen.getByText("还没有自选股")).toBeInTheDocument();
  });

  it("opens a manually watched stock through the dedicated single-stock loader", async () => {
    const user = userEvent.setup();
    const loadDecision = vi.fn().mockResolvedValue(decisions.snapshots[0]);
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue({ snapshots: [], errors: { "600001": "批量补全失败" } })}
          loadDecision={loadDecision}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadKline={vi.fn(() => new Promise<never>(() => undefined))}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    await user.click(await screen.findByText("甲公司"));
    expect(loadDecision).toHaveBeenCalledWith("600001");
    expect(await screen.findByRole("dialog", { name: "甲公司" })).toBeInTheDocument();
  });

  it("shows RSI state and recent bull confirmation in the desktop watchlist table", async () => {
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue(decisions)}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    expect(await screen.findByRole("columnheader", { name: "RSI指标状态" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "多头确认" })).toBeInTheDocument();
    expect(await screen.findByText("健康回踩")).toBeInTheDocument();
    expect(screen.getByText("近3日确认")).toBeInTheDocument();
  });

  it("uses the decision snapshot as the only comparable watchlist score", async () => {
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue({
            snapshots: [{ ...decisions.snapshots[0], score: 74 }],
            errors: {},
          })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    expect(await screen.findByRole("columnheader", { name: "当前机会分" })).toBeInTheDocument();
    expect(await screen.findByText("74.00")).toBeInTheDocument();
    expect(screen.queryByText("72.00")).not.toBeInTheDocument();
  });
  it("ignores an older response when the same stock is closed and reopened", async () => {
    const user = userEvent.setup();
    let resolveFirst!: (snapshot: DecisionSnapshot) => void;
    let resolveSecond!: (snapshot: DecisionSnapshot) => void;
    const loadDecision = vi
      .fn()
      .mockImplementationOnce(() => new Promise<DecisionSnapshot>((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise<DecisionSnapshot>((resolve) => { resolveSecond = resolve; }));

    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue({ snapshots: [], errors: {} })}
          loadDecision={loadDecision}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadKline={vi.fn(() => new Promise<never>(() => undefined))}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    await user.click(await screen.findByText(stockQuote.name));
    await user.click(screen.getAllByRole("button", { name: "关闭股票详情" })[0]);
    await user.click(screen.getByText(stockQuote.name));

    resolveSecond({ ...decisions.snapshots[0], score: 88 });
    expect(await within(screen.getByRole("dialog")).findByText("88.00")).toBeInTheDocument();

    resolveFirst({ ...decisions.snapshots[0], score: 61 });
    await waitFor(() => expect(within(screen.getByRole("dialog")).queryByText("61.00")).not.toBeInTheDocument());
    expect(within(screen.getByRole("dialog")).getByText("88.00")).toBeInTheDocument();
  });

  it("opens a pending A-share detail immediately instead of ignoring the row click", async () => {
    const user = userEvent.setup();
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "pending" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "pending" })}
          loadDecisions={vi.fn(() => new Promise<DecisionSnapshotBatch>(() => undefined))}
          loadDecision={vi.fn(() => new Promise<DecisionSnapshot>(() => undefined))}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadKline={vi.fn(() => new Promise<never>(() => undefined))}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    await user.click(await screen.findByText(stockQuote.name));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("正在加载最新详情...")).toBeInTheDocument();
  });
  it("opens a decision-only watched stock and shows its full-market fund score", async () => {
    const user = userEvent.setup();
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue(decisions)}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadKline={vi.fn(() => new Promise<never>(() => undefined))}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    await user.click(await screen.findByText("甲公司"));
    expect(screen.getByRole("dialog", { name: "甲公司" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "评分拆解" }));
    expect(screen.getByText("主力资金").parentElement).toHaveTextContent("82.5");
  });
  afterEach(() => {
    window.matchMedia = originalMatchMedia;
  });

  it("lets the mobile watchlist use the remaining viewport instead of capping its height", () => {
    expect(styles).toMatch(
      /@media \(max-width: 767px\)[\s\S]*?\.watchlist-page \.mobile-ranking-list\s*\{[\s\S]*?flex: 1 1 0;[\s\S]*?max-height: none;/,
    );
    expect(styles).toMatch(
      /@media \(max-width: 767px\)[\s\S]*?\.watchlist-page \.mobile-ranking-viewport\s*\{[\s\S]*?flex: 1 1 auto;/,
    );
  });

  it("uses score, price, action, and sector as the mobile watchlist decision hierarchy", async () => {
    useMobileViewport();
    const { container } = render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadDecisions={vi.fn().mockResolvedValue(decisions)}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    const firstCard = (await screen.findAllByTestId("mobile-ranking-row"))[0];
    expect(Array.from(firstCard.querySelectorAll(".mobile-ranking-primary dt"), (term) => term.textContent)).toEqual([
      "机会分",
      "价格 / 涨跌",
      "操作建议",
    ]);
    expect(within(firstCard).getByText("进场条件已确认")).toBeInTheDocument();
    expect(within(firstCard).getByText("板块")).toBeInTheDocument();
    expect(within(firstCard).getByText("半导体")).toBeInTheDocument();

    const viewport = container.querySelector<HTMLElement>(".mobile-ranking-viewport");
    expect(viewport).not.toBeNull();
    Object.defineProperty(viewport!, "scrollTop", { configurable: true, value: 48 });
    fireEvent.scroll(viewport!);
    expect(container.querySelector(".ranking-page")).toHaveAttribute("data-list-scrolled", "true");
    await new Promise((resolve) => window.setTimeout(resolve, 200));
  });

  it("separates holdings from watched stocks and supports manual position entry", async () => {
    const user = userEvent.setup();
    const portfolio: PortfolioPositionsResponse = {
      items: [{
        id: "position-1",
        market: "A",
        symbol: "000001",
        code: "000001",
        name: "平安银行",
        quantity: 1000,
        average_cost: 10,
        latest_price: 11,
        market_value: 11000,
        unrealized_pnl: 1000,
        return_percent: 10,
        quote_available: true,
        quote_as_of: "2026-07-10T15:00:00+08:00",
        created_at: "2026-07-10T15:00:00+08:00",
        updated_at: "2026-07-10T15:00:00+08:00",
      }],
      quote_warning: null,
    };
    const savedPosition = {
      ...portfolio.items[0],
      id: "position-2",
      symbol: "600000",
      code: "600000",
      name: "浦发银行",
      quantity: 100,
      average_cost: 12.5,
    };
    const addPosition = vi.fn().mockResolvedValue(savedPosition);
    const loadDecisions = vi.fn().mockImplementation(async (codes: string[]) => ({
      ...decisions,
      snapshots: decisions.snapshots.filter((snapshot) => codes.includes(snapshot.code)),
    }));
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadPositions={vi.fn().mockResolvedValue(portfolio)}
          addPosition={addPosition}
          loadDecisions={loadDecisions}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    expect(await screen.findByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("平安银行")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "持仓" }));
    expect(screen.getByText("持有市值")).toBeInTheDocument();
    expect(screen.getByText("11,000.00")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "添加持仓" }));
    await user.type(screen.getByLabelText("股票代码"), "600000");
    await user.type(screen.getByLabelText("持仓数量"), "100");
    await user.type(screen.getByLabelText("平均成本"), "12.5");
    await user.click(within(screen.getByRole("dialog", { name: "手动添加持仓" })).getByRole("button", { name: "添加持仓" }));

    await waitFor(() => expect(addPosition).toHaveBeenCalledWith(expect.objectContaining({
      symbol: "600000",
      quantity: 100,
      average_cost: 12.5,
    })));
    await waitFor(() => expect(loadDecisions).toHaveBeenCalledWith(expect.arrayContaining(["600000"])));
    await waitFor(() => expect(screen.getByText("浦发银行")).toBeInTheDocument());
    const stored = JSON.parse(window.localStorage.getItem("novae:watchlist:v2") ?? "[]");
    expect(stored).toEqual(expect.arrayContaining([expect.objectContaining({ symbol: "600000" })]));
  });

  it("shows a mobile holding as decision, cost, quantity, then portfolio actions", async () => {
    useMobileViewport();
    const user = userEvent.setup();
    const portfolio: PortfolioPositionsResponse = {
      items: [{
        id: "position-mobile",
        market: "A",
        symbol: "000001",
        code: "000001",
        name: "平安银行",
        quantity: 1900,
        average_cost: 131.12,
        latest_price: 132.5,
        market_value: 251750,
        unrealized_pnl: 2622,
        return_percent: 1.06,
        quote_available: true,
        quote_as_of: "2026-07-10T15:00:00+08:00",
        created_at: "2026-07-10T15:00:00+08:00",
        updated_at: "2026-07-10T15:00:00+08:00",
      }],
      quote_warning: null,
    };
    const positionDecisions: DecisionSnapshotBatch = {
      snapshots: [{
        ...decisions.snapshots[0],
        code: "000001",
        exchange: "SZ",
        name: "平安银行",
        sector: "银行",
        quote: { ...stockQuote, code: "000001", exchange: "SZ", name: "平安银行", price: 132.5 },
      }],
      errors: {},
    };
    const loadDecisions = vi.fn().mockResolvedValue(positionDecisions);

    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadPositions={vi.fn().mockResolvedValue(portfolio)}
          loadDecisions={loadDecisions}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    const allViewCard = (await screen.findByText("平安银行")).closest("[data-testid='mobile-ranking-row']");
    expect(within(allViewCard as HTMLElement).getByText("银行")).toBeInTheDocument();

    await user.click(await screen.findByRole("tab", { name: "持仓" }));
    const card = screen.getByText("平安银行").closest("[data-testid='mobile-ranking-row']");
    expect(card).not.toBeNull();
    const holding = within(card as HTMLElement);
    expect(holding.getByText("74.00")).toBeInTheDocument();
    expect(holding.getByText("进场条件已确认")).toBeInTheDocument();
    expect(holding.getByText("成本")).toBeInTheDocument();
    expect(holding.getByText("131.12")).toBeInTheDocument();
    expect(holding.getByText("数量")).toBeInTheDocument();
    expect(holding.getByText("1,900股")).toBeInTheDocument();
    expect(holding.getByRole("button", { name: "诊股 平安银行" })).toHaveClass("position-diagnosis-trigger");
    expect(holding.getByRole("button", { name: "编辑持仓 平安银行" })).toBeInTheDocument();
    expect(holding.getByRole("button", { name: "删除持仓 平安银行" })).toBeInTheDocument();
    expect(loadDecisions).toHaveBeenCalledWith(expect.arrayContaining(["000001"]));
  });
  it("opens connection settings before position entry when the session is unavailable", async () => {
    const user = userEvent.setup();
    const onOpenSettings = vi.fn();
    const loadAuthStatus = vi.fn().mockResolvedValue({
      authorized: false,
      expires_at: null,
      scope: null,
      personal_api_enabled: true,
    });
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          loadPositions={vi.fn().mockRejectedValue(new ApiError("需要有效连接", 401))}
          loadAuthStatus={loadAuthStatus}
          onOpenRadar={vi.fn()}
          onOpenSettings={onOpenSettings}
        />
      </WatchlistProvider>,
    );

    await waitFor(() => expect(screen.getByText("连接后可同步持仓；本地自选不受影响。")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "添加持仓" }));

    await waitFor(() => expect(loadAuthStatus).toHaveBeenCalledTimes(1));
    expect(onOpenSettings).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog", { name: "手动添加持仓" })).not.toBeInTheDocument();
  });

  it("shows same-symbol US and JP entries with their real markets and removes only the selected one", async () => {
    window.localStorage.clear();
    window.localStorage.setItem("novae:watchlist:v2", JSON.stringify([
      {
        market: "US",
        symbol: "7203",
        code: "7203",
        exchange: "SZ",
        name: "Toyota US",
        addedAt: "2026-07-10T15:00:00+08:00",
      },
      {
        market: "JP",
        symbol: "7203",
        code: "7203",
        exchange: "SZ",
        name: "Toyota JP",
        addedAt: "2026-07-10T15:00:00+08:00",
      },
    ]));
    const user = userEvent.setup();
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={vi.fn().mockResolvedValue(quotes)}
          loadSparklines={vi.fn().mockResolvedValue(sparklines)}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    expect(await screen.findByText("US · 7203")).toBeInTheDocument();
    expect(screen.getByText("JP · 7203")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "取消关注 Toyota US" }));

    expect(screen.queryByText("Toyota US")).not.toBeInTheDocument();
    expect(screen.getByText("Toyota JP")).toBeInTheDocument();
  });

  it("requests live quotes only for A-share rows and keeps same-symbol overseas snapshots isolated", async () => {
    window.localStorage.clear();
    window.localStorage.setItem("novae:watchlist:v2", JSON.stringify([
      {
        market: "A", symbol: "600001", code: "600001", exchange: "SH", name: "甲公司", addedAt: "2026-07-10T15:00:00+08:00",
        snapshot: { source: "radar", score: 72, confidence: 81, riskGate: "caution", sector: "半导体", fundFlow: 65, price: 12, pct: 2, marketCap: 10000000000 },
      },
      {
        market: "US", symbol: "600001", code: "600001", exchange: "SZ", name: "US 同代码", addedAt: "2026-07-10T15:00:00+08:00",
        snapshot: { source: "radar", score: 72, confidence: 81, riskGate: "caution", sector: "海外", fundFlow: 65, price: 101, pct: 2, marketCap: 10000000000 },
      },
      {
        market: "JP", symbol: "600001", code: "600001", exchange: "SZ", name: "JP 同代码", addedAt: "2026-07-10T15:00:00+08:00",
        snapshot: { source: "radar", score: 72, confidence: 81, riskGate: "caution", sector: "海外", fundFlow: 65, price: 202, pct: 2, marketCap: 10000000000 },
      },
    ]));
    const loadQuotes = vi.fn().mockResolvedValue({
      ...quotes,
      requested_count: 1,
      quotes: [{ ...stockQuote, price: 99, pct: 3 }],
    });
    const loadSparklines = vi.fn().mockResolvedValue(sparklines);
    render(
      <WatchlistProvider api={offlineApi}>
        <WatchlistPage
          loadRadar={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadPotential={vi.fn().mockResolvedValue({ data: null, refresh_job: null, message: "暂无" })}
          loadQuotes={loadQuotes}
          loadSparklines={loadSparklines}
          onOpenRadar={vi.fn()}
        />
      </WatchlistProvider>,
    );

    await waitFor(() => expect(loadQuotes).toHaveBeenCalledWith(["600001"], expect.anything()));
    expect(loadSparklines).toHaveBeenCalledWith(["600001"], expect.anything());
    expect(await screen.findByText("101.00")).toBeInTheDocument();
    expect(screen.getByText("202.00")).toBeInTheDocument();
  });
});
