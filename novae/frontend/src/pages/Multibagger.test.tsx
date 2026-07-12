import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  LiveQuoteBatch,
  PotentialReadResponse,
  SparklineBatch,
} from "../lib/api";
import { MultibaggerPage } from "./Multibagger";

const response: PotentialReadResponse = {
  data: {
    meta: {
      source: "cninfo+tencent+mootdx+sina",
      as_of: "2026-07-10T15:00:00+08:00",
      trade_date: "2026-07-10",
      market_phase: "after_close",
      cache_state: "fresh",
      warnings: [],
    },
    score_version: "potential-v1.0.0",
    method_note: "面向未来 6-24 个月的研究候选排序；缺失维度按 0 分处理。",
    universe_count: 6212,
    eligible_count: 4118,
    candidate_count: 300,
    deep_candidate_count: 120,
    blocked_count: 4,
    rows: [
      {
        rank: 1,
        code: "600001",
        exchange: "SH",
        name: "成长公司",
        score: 60,
        confidence: 76,
        growth_stage: "accelerating",
        risk_gate: "caution",
        risk_flags: ["风险数据未完整核验"],
        dimension_scores: { growth_quality: 80, industry_space: null },
        contributions: { growth_quality: 16, industry_space: 0 },
        missing_dimensions: ["industry_space"],
        quote: {
          code: "600001",
          exchange: "SH",
          name: "成长公司",
          price: 20,
          pct: 1,
          volume: null,
          amount: 500000000,
          turnover: 2,
          market_cap: 8000000000,
          timestamp: "2026-07-10T15:00:00+08:00",
        },
        fundamentals: {
          report_period: "2026-03-31",
          financial_periods: 8,
          revenue_yoy: 30,
          net_profit_yoy: 35,
          gross_margin: 40,
          net_margin: 15,
          debt_ratio: 35,
          current_ratio: 1.5,
          ocf_to_profit: 120,
          roe: 18,
          rd_ratio: 6,
          pe_ttm: 25,
          pb: 3,
          market_cap: 8000000000,
          revenue: 100,
          net_profit: 15,
          operating_cash_flow: 18,
          missing_fields: [],
        },
        technical: null,
        sector: null,
        catalyst_labels: [],
        research_summary: "成长加速。",
        rank_change: null,
      },
      {
        rank: 2,
        code: "000001",
        exchange: "SZ",
        name: "成熟公司",
        score: 45,
        confidence: 70,
        growth_stage: "mature",
        risk_gate: "caution",
        risk_flags: [],
        dimension_scores: { growth_quality: 45, industry_space: null },
        contributions: { growth_quality: 9, industry_space: 0 },
        missing_dimensions: ["industry_space"],
        quote: {
          code: "000001",
          exchange: "SZ",
          name: "成熟公司",
          price: 10,
          pct: 0,
          volume: null,
          amount: 400000000,
          turnover: 1,
          market_cap: 50000000000,
          timestamp: "2026-07-10T15:00:00+08:00",
        },
        fundamentals: {
          report_period: "2026-03-31",
          financial_periods: 8,
          revenue_yoy: 5,
          net_profit_yoy: 4,
          gross_margin: 30,
          net_margin: 10,
          debt_ratio: 45,
          current_ratio: 1.2,
          ocf_to_profit: 100,
          roe: 10,
          rd_ratio: 2,
          pe_ttm: 15,
          pb: 1.5,
          market_cap: 50000000000,
          revenue: 100,
          net_profit: 10,
          operating_cash_flow: 10,
          missing_fields: [],
        },
        technical: null,
        sector: "银行",
        catalyst_labels: [],
        research_summary: "成熟经营。",
        rank_change: null,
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

describe("MultibaggerPage", () => {
  it("filters growth stages and keeps missing dimensions explicit", async () => {
    const user = userEvent.setup();
    render(
      <MultibaggerPage
        loadRanking={vi.fn().mockResolvedValue(response)}
        loadQuotes={vi.fn().mockResolvedValue(emptyQuotes)}
        loadSparklines={vi.fn().mockResolvedValue(emptySparklines)}
        pollIntervalMs={600000}
      />,
    );

    expect(await screen.findByText("成长公司")).toBeInTheDocument();
    expect(screen.getByText(/缺失维度按 0 分/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("成长阶段"), "mature");

    expect(screen.queryByText("成长公司")).not.toBeInTheDocument();
    expect(screen.getByText("成熟公司")).toBeInTheDocument();
  });
});
