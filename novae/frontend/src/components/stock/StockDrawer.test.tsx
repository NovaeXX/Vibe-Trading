import { readFileSync } from "node:fs";

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { DecisionSnapshot, PotentialRow, RadarRow } from "../../lib/api";
import { StockDrawer } from "./StockDrawer";

const styles = readFileSync("src/styles.css", "utf8");

const row: RadarRow = {
  rank: 1,
  code: "600001",
  exchange: "SH",
  name: "甲公司",
  score: 72,
  confidence: 81,
  timing_score: 78.4,
  risk_gate: "caution",
  risk_flags: ["近期存在减持公告"],
  risk_data_complete: true,
  dimension_scores: { momentum: 70, fund_flow: 65 },
  contributions: { momentum: 14, fund_flow: 9.75 },
  missing_dimensions: [],
  quote: {
    code: "600001",
    exchange: "SH",
    name: "甲公司",
    price: 12,
    pct: 2,
    volume: null,
    amount: 500000000,
    turnover: 2,
    timestamp: "2026-07-10T15:00:00+08:00",
  },
  sector: "半导体",
  catalyst_labels: ["减持公告"],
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
    state: "wait_confirmation",
    entry_low: 9.8,
    entry_high: 10.1,
    target_low: 10.8,
    target_high: 11.4,
    stop_loss: 9.5,
    risk_reward_ratio: 1.72,
    trigger: "等待确认",
    rationale: "先核验公告风险",
  },
  rank_change: null,
  dragon_tiger: {
    latest_date: "2026-07-09",
    appearances_20d: 3,
    net_buy: -80000000,
    turnover: 24.5,
    reasons: ["日换手率达到20%"],
    institutional_net: -12000000,
    anomaly: true,
  },
  unlock: {
    next_date: "2026-07-20",
    ratio: 6.5,
    max_ratio_date: "2026-07-20",
    shares: 10000000,
    stock_type: "首发原股东限售股份",
  },
  announcements: [
    {
      id: "announcement-1",
      title: "股东减持计划公告",
      published_at: "2026-07-10T09:00:00+08:00",
      category: "权益变动",
      url: "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=announcement-1",
      pdf_url: "https://static.cninfo.com.cn/announcement-1.pdf",
      risk_level: "caution",
      parse_status: "metadata",
    },
  ],
};

describe("StockDrawer", () => {
  it("defines the two-column trade plan rule at the 767px mobile breakpoint", () => {
    expect(styles).toMatch(
      /@media \(max-width: 767px\) \{\s*\.entry-plan-grid \{\s*grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);\s*\}\s*\}/,
    );
  });

  it("opens desktop technical help into the drawer instead of clipping it", () => {
    expect(styles).toMatch(
      /\.technical-strategy \.observation-info-panel \{[^}]*left: 0;[^}]*right: auto;/s,
    );
    expect(styles).toMatch(
      /\.technical-strategy \.observation-info-panel > span \{[^}]*display: block;/s,
    );
  });

  it("shows only the three actionable trade plan values and keeps the risk ratio in technical help", async () => {
    const user = userEvent.setup();
    render(
      <StockDrawer
        row={{
          ...row,
          technical: {
            ma5: 10,
            ma10: 9.9,
            ma20: 9.8,
            atr14: 0.3,
            support: 9.5,
            resistance: 11.4,
            trend_score: 70,
          },
        }}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    const tradePlan = screen.getByLabelText("交易计划");
    expect(tradePlan).toHaveTextContent("参考买入区 9.80–10.10");
    expect(tradePlan).toHaveTextContent("分批止盈区 10.80–11.40");
    expect(tradePlan).toHaveTextContent("风险线 9.50");
    expect(tradePlan).not.toHaveTextContent("收益风险比");

    await user.click(screen.getByRole("button", { name: "查看技术策略计算方法" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("收益风险比 1.72");
  });

  it("separates the current entry state from its trigger rule", () => {
    render(
      <StockDrawer
        row={{
          ...row,
          entry_plan: {
            ...row.entry_plan,
            state: "do_not_chase",
            trigger: "进入参考买入区，盘中时机分达到 70",
            rationale: "价格涨幅过高，暂不追价。",
          },
        }}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByText("当前入场状态").nextElementSibling).toHaveTextContent("不可追价");
    expect(screen.getByText("条件触发规则").nextElementSibling).toHaveTextContent(
      "进入参考买入区，盘中时机分达到 70",
    );
  });

  it("uses a clear missing state when every trade plan price is unavailable", () => {
    const incompletePlan: RadarRow = {
      ...row,
      entry_plan: {
        ...row.entry_plan,
        entry_low: null,
        entry_high: null,
        target_low: null,
        target_high: null,
        stop_loss: null,
        risk_reward_ratio: null,
      },
    };
    render(
      <StockDrawer
        row={incompletePlan}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByText("入场条件尚未形成，暂不生成交易区间")).toBeInTheDocument();
    expect(screen.queryByText(/参考买入区/)).not.toBeInTheDocument();
  });

  it("uses only the missing state when one trade plan field is unavailable", () => {
    const incompletePlan: RadarRow = {
      ...row,
      entry_plan: {
        ...row.entry_plan,
        target_high: null,
      },
    };
    render(
      <StockDrawer
        row={incompletePlan}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByText("交易区间数据不完整，请等待下一次更新")).toBeInTheDocument();
    expect(screen.queryByLabelText("交易计划")).not.toBeInTheDocument();
    expect(screen.queryByText(/分批止盈区/)).not.toBeInTheDocument();
  });

  it("uses the Tonghuashun-style chart with daily K selected by default", () => {
    const loadKline = vi.fn(() => new Promise<never>(() => undefined));
    render(
      <StockDrawer
        row={row}
        onClose={vi.fn()}
        loadKline={loadKline}
      />,
    );

    expect(screen.getByRole("tab", { name: "K线图" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("region", { name: "同花顺K线图" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "日K" })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByText("1分钟K线")).not.toBeInTheDocument();
    expect(loadKline).toHaveBeenCalledWith(
      "600001",
      expect.objectContaining({
        signal: expect.any(AbortSignal), interval: "1d", limit: 260,
      }),
    );
  });

  it("shows concise technical guidance and keeps secondary metrics in help", async () => {
    const user = userEvent.setup();
    render(
      <StockDrawer
        row={{
          ...row,
          technical: {
            ma5: 130,
            ma10: 129,
            ma20: 128,
            atr14: 3,
            support: 99,
            resistance: 160,
            trend_state: "bull",
            trend_score: 80,
            rsi14: 57.2,
            rsi_state: "strong",
            fibonacci_state: "golden_pullback",
            fibonacci_swing_low: 99,
            fibonacci_swing_high: 160,
            fibonacci_23_6: 145.6,
            fibonacci_38_2: 136.7,
            fibonacci_50: 129.5,
            fibonacci_61_8: 122.3,
            fibonacci_78_6: 112.05,
          },
          quote: { ...row.quote, price: 130 },
        }}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    const strategy = screen.getByLabelText("ATR RSI 斐波那契策略状态");
    expect(screen.getByText("趋势状态").nextElementSibling).toHaveTextContent("多头");
    expect(screen.getByText("RSI 状态").nextElementSibling).toHaveTextContent("强势 · 57.20");
    expect(screen.getByText("斐波那契位置").nextElementSibling).toHaveTextContent("黄金回撤区");
    expect(screen.getByText("最近支撑").nextElementSibling).toHaveTextContent("50% · 129.50");
    expect(screen.getByText("最近压力").nextElementSibling).toHaveTextContent("38.2% · 136.70");
    expect(strategy).not.toHaveTextContent("ATR(14)");
    expect(strategy).not.toHaveTextContent("波段区间");
    expect(strategy).not.toHaveTextContent("强支撑");

    await user.click(screen.getByRole("button", { name: "查看技术策略计算方法" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("ATR(14) 3.00");
    expect(screen.getByRole("tooltip")).toHaveTextContent("波段区间 99.00–160.00");
  });

  it("uses the live price for the current Fibonacci position", () => {
    render(
      <StockDrawer
        row={{
          ...row,
          technical: {
            ma5: 150,
            ma10: 145,
            ma20: 140,
            atr14: 3,
            support: 99,
            resistance: 160,
            trend_state: "bull",
            trend_score: 80,
            fibonacci_state: "golden_pullback",
            fibonacci_swing_low: 99,
            fibonacci_swing_high: 160,
            fibonacci_23_6: 145.6,
            fibonacci_38_2: 136.7,
            fibonacci_50: 129.5,
            fibonacci_61_8: 122.3,
            fibonacci_78_6: 112.05,
          },
          quote: { ...row.quote, price: 150 },
        }}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByText("斐波那契位置").nextElementSibling).toHaveTextContent("浅回撤");
  });

  it("uses the latest daily close for detail guidance when both quote prices are invalid", async () => {
    render(
      <StockDrawer
        row={{
          ...row,
          quote: { ...row.quote, price: null },
          technical: {
            ma5: 130,
            ma10: 129,
            ma20: 128,
            atr14: 3,
            support: 99,
            resistance: 160,
            trend_state: "bull",
            trend_score: 80,
            fibonacci_swing_low: 99,
            fibonacci_swing_high: 160,
            fibonacci_23_6: 145.6,
            fibonacci_38_2: 136.7,
            fibonacci_50: 129.5,
            fibonacci_61_8: 122.3,
            fibonacci_78_6: 112.05,
          },
        }}
        liveQuote={{ ...row.quote, price: null }}
        onClose={vi.fn()}
        loadKline={vi.fn().mockResolvedValue({
          meta: {
            source: "test",
            as_of: "2026-07-28T15:00:00+08:00",
            trade_date: "2026-07-28",
            market_phase: "after_close",
            cache_state: "fresh",
            warnings: [],
          },
          code: "600001",
          exchange: "SH",
          interval: "1d",
          bars: [{
            timestamp: "2026-07-28T15:00:00+08:00",
            open: 128,
            close: 130,
            high: 131,
            low: 127,
            volume: 100_000,
            amount: 13_000_000,
          }],
        })}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("最近支撑").nextElementSibling).toHaveTextContent("50% · 129.50");
    });
    expect(screen.getByText("最近压力").nextElementSibling).toHaveTextContent("38.2% · 136.70");
  });

  it("shows Fibonacci numeric guidance for a potential stock", () => {
    const potential: PotentialRow = {
      rank: 1,
      code: "300001",
      exchange: "SZ",
      name: "潜力公司",
      score: 70,
      confidence: 75,
      growth_stage: "accelerating",
      risk_gate: "passed",
      risk_flags: [],
      dimension_scores: {},
      contributions: {},
      missing_dimensions: [],
      quote: {
        ...row.quote,
        code: "300001",
        exchange: "SZ",
        name: "潜力公司",
        price: 130,
      },
      fundamentals: {
        report_period: null,
        financial_periods: 0,
        revenue_yoy: null,
        net_profit_yoy: null,
        gross_margin: null,
        net_margin: null,
        debt_ratio: null,
        current_ratio: null,
        ocf_to_profit: null,
        roe: null,
        rd_ratio: null,
        pe_ttm: null,
        pb: null,
        market_cap: null,
        revenue: null,
        net_profit: null,
        operating_cash_flow: null,
        missing_fields: [],
      },
      technical: {
        ma5: 130,
        ma10: 129,
        ma20: 128,
        atr14: 3,
        support: 99,
        resistance: 160,
        trend_state: "bull",
        trend_score: 80,
        fibonacci_state: "golden_pullback",
        fibonacci_swing_low: 99,
        fibonacci_swing_high: 160,
        fibonacci_23_6: 145.6,
        fibonacci_38_2: 136.7,
        fibonacci_50: 129.5,
        fibonacci_61_8: 122.3,
        fibonacci_78_6: 112.05,
      },
      sector: "半导体",
      catalyst_labels: [],
      research_summary: "研究摘要",
      rank_change: null,
    };

    render(
      <StockDrawer
        row={potential}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByText("最近支撑").nextElementSibling).toHaveTextContent("50% · 129.50");
    expect(screen.getByText("最近压力").nextElementSibling).toHaveTextContent("38.2% · 136.70");
    expect(screen.getByText("研究摘要")).toBeInTheDocument();
  });

  it("keeps the active detail tab when live data refreshes the same stock", async () => {
    const user = userEvent.setup();
    const loadKline = vi.fn(() => new Promise<never>(() => undefined));
    const { rerender } = render(
      <StockDrawer
        row={row}
        onClose={vi.fn()}
        loadKline={loadKline}
      />,
    );

    await user.click(screen.getByRole("tab", { name: "五维诊股" }));
    expect(screen.getByRole("tab", { name: "五维诊股" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    rerender(
      <StockDrawer
        row={{
          ...row,
          quote: { ...row.quote, price: 12.1, pct: 2.5 },
        }}
        onClose={vi.fn()}
        loadKline={loadKline}
      />,
    );

    expect(screen.getByRole("tab", { name: "五维诊股" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("region", { name: "五维诊股" })).toBeInTheDocument();
    expect(loadKline).toHaveBeenCalledTimes(1);
  });

  it("keeps other detail tabs usable when every returned K-line bar is invalid", async () => {
    const user = userEvent.setup();
    render(
      <StockDrawer
        row={row}
        onClose={vi.fn()}
        loadKline={vi.fn().mockResolvedValue({
          meta: {
            source: "test",
            as_of: "2026-07-18T15:00:00+08:00",
            trade_date: "2026-07-18",
            market_phase: "after_close",
            cache_state: "fresh",
            warnings: [],
          },
          code: "600001",
          exchange: "SH",
          interval: "1d",
          bars: [{
            timestamp: "invalid",
            open: 10,
            high: 8,
            low: 12,
            close: 10.5,
            volume: -1,
            amount: null,
          }],
        })}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "K 线数据格式异常，暂时无法显示图表。",
      );
    });
    await user.click(screen.getByRole("tab", { name: "评分拆解" }));
    expect(screen.getByRole("region", { name: "评分拆解" })).toBeInTheDocument();
  });

  it("renders a decision-only watchlist stock with fund flow and provisional history", async () => {
    const user = userEvent.setup();
    const decision: DecisionSnapshot = {
      code: "600000",
      exchange: "SH",
      name: "浦发银行",
      sector: "银行",
      quote: { ...row.quote, code: "600000", name: "浦发银行", price: 12.5 },
      score: 68.2,
      dimension_scores: { trend_structure: 70, fund_flow: 82.5, historical_performance: null },
      dimension_statuses: { historical_performance: "样本不足" },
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
      confidence: 80,
      risk_gate: "caution",
      risk_flags: ["风险数据未完整核验"],
      technical: null,
      entry_plan: {
        state: "wait_confirmation",
        entry_low: null,
        entry_high: null,
        target_low: null,
        target_high: null,
        stop_loss: null,
        risk_reward_ratio: null,
        missing_conditions: ["均线尚未形成多头结构"],
        trigger: "等待趋势确认",
        rationale: "入场条件尚未形成。",
      },
      generated_at: "2026-07-20T15:00:00+08:00",
      data_as_of: "2026-07-20T15:00:00+08:00",
      warnings: [],
    };
    render(
      <StockDrawer
        row={decision}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByRole("dialog", { name: "浦发银行" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "评分拆解" }));
    expect(screen.getByText("主力资金").parentElement).toHaveTextContent("82.5");
    expect(screen.getByText("历史信号表现").parentElement).toHaveTextContent("样本不足");
    expect(screen.queryByText("贡献 0.00")).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "风险与缺失" }));
    expect(screen.getByText(/试算样本，样本数 18/)).toBeInTheDocument();
    expect(screen.getByText(/1日 55.60%/)).toBeInTheDocument();
  });

  it("keeps a decision-only detail visible when the API omits null trade-plan fields", () => {
    const serializedDecision = {
      code: "600000",
      exchange: "SH",
      name: "浦发银行",
      sector: "银行",
      quote: { ...row.quote, code: "600000", name: "浦发银行", price: 12.5 },
      score: 68.2,
      dimension_scores: { trend_structure: 70, fund_flow: 82.5 },
      confidence: 80,
      risk_gate: "caution",
      risk_flags: ["风险数据未完整核验"],
      entry_plan: {
        state: "wait_confirmation",
        missing_conditions: ["均线尚未形成多头结构"],
        trigger: "等待趋势确认",
        rationale: "入场条件尚未形成。",
      },
      generated_at: "2026-07-20T15:00:00+08:00",
      data_as_of: "2026-07-20T15:00:00+08:00",
      warnings: [],
    } as unknown as DecisionSnapshot;

    render(
      <StockDrawer
        row={serializedDecision}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
      />,
    );

    expect(screen.getByRole("dialog", { name: "浦发银行" })).toBeInTheDocument();
    expect(screen.getByText("入场条件尚未形成，暂不生成交易区间")).toBeInTheDocument();
  });
  it("shows risk evidence and keeps the source link when a PDF cannot be parsed", async () => {
    const user = userEvent.setup();
    const loadAnnouncement = vi.fn().mockResolvedValue({
      announcement_id: "announcement-1",
      status: "unparseable",
      text: null,
      source_url: "https://static.cninfo.com.cn/announcement-1.pdf",
      parsed_at: "2026-07-10T15:01:00+08:00",
      error: null,
    });
    render(
      <StockDrawer
        row={row}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
        loadAnnouncement={loadAnnouncement}
      />,
    );

    await user.click(screen.getByRole("tab", { name: "风险与缺失" }));

    expect(screen.getByText("20日上榜 3 次")).toBeInTheDocument();
    expect(screen.getByText("解禁比例 6.50%")).toBeInTheDocument();
    expect(screen.getByText("股东减持计划公告")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "读取公告全文" }));

    expect(await screen.findByText("该公告为扫描版，暂不能提取文字")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "在巨潮资讯查看原文" })).toHaveAttribute(
      "href",
      "https://static.cninfo.com.cn/announcement-1.pdf",
    );
  });

  it("loads the complete company announcement list on demand and reads full text", async () => {
    const user = userEvent.setup();
    const loadStockAnnouncements = vi.fn().mockResolvedValue({
      source: "cninfo",
      as_of: "2026-07-10T15:00:00+08:00",
      warnings: [],
      announcements: [
        {
          id: "announcement-2",
          code: "600001",
          title: "2026年半年度业绩预告",
          category: "业绩预告",
          published_at: "2026-07-09T18:00:00+08:00",
          url: "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=announcement-2",
          pdf_url: "https://static.cninfo.com.cn/announcement-2.pdf",
        },
      ],
    });
    const loadAnnouncement = vi.fn().mockResolvedValue({
      announcement_id: "announcement-2",
      status: "ready",
      text: "预计本报告期归属于上市公司股东的净利润同比增长。",
      source_url: "https://static.cninfo.com.cn/announcement-2.pdf",
      parsed_at: "2026-07-10T15:01:00+08:00",
      error: null,
    });
    render(
      <StockDrawer
        row={row}
        onClose={vi.fn()}
        loadKline={vi.fn(() => new Promise<never>(() => undefined))}
        loadStockAnnouncements={loadStockAnnouncements}
        loadAnnouncement={loadAnnouncement}
      />,
    );

    await user.click(screen.getByRole("tab", { name: "公司公告" }));

    expect(await screen.findByText("2026年半年度业绩预告")).toBeInTheDocument();
    expect(loadStockAnnouncements).toHaveBeenCalledWith(
      "600001",
      20,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );

    await user.click(screen.getByRole("button", { name: "读取公告全文" }));

    expect(
      await screen.findByText("预计本报告期归属于上市公司股东的净利润同比增长。"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "在巨潮资讯查看原文" })).toHaveAttribute(
      "href",
      "https://static.cninfo.com.cn/announcement-2.pdf",
    );
  });
});
