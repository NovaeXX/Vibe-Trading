import type {
  AuctionDetailPayload,
  AuctionObservation,
  AuctionObservationDetailPayload,
  AuctionPerformancePayload,
  AuctionRankingPayload,
  AuctionRow,
  AuctionSignal,
  AuctionSimulatedTrade,
  MarketQuote,
} from "../lib/api";

export type AuctionDemoPhase = "preview" | "order" | "holding" | "sold" | "formal" | "closed";

const strategyVersion = "auction-board-v1.4.0";
const tradeDate = "2026-08-11";
const targetTradeDate = "2026-08-12";

export function resolveAuctionDemo(search: string, isDevelopment: boolean): AuctionDemoPhase | null {
  if (!isDevelopment) return null;
  const value = new URLSearchParams(search).get("auction_demo");
  return value === "preview" || value === "order" || value === "holding" || value === "sold" || value === "formal" || value === "closed" ? value : null;
}

function quote(code: string, exchange: "SH" | "SZ", name: string, price: number, pct: number, timestamp: string): MarketQuote {
  return { code, exchange, name, price, pct, volume: 18_600_000, amount: 268_000_000, turnover: 8.7, timestamp };
}

function signal(
  index: number,
  code: string,
  exchange: "SH" | "SZ",
  name: string,
  score: number,
  state: AuctionSignal["formal_state"],
  industry: string,
): AuctionSignal {
  const previousClose = 10 + index * 3.2;
  const auctionPrice = previousClose * (1 + (9.2 - index * 0.7) / 100);
  return {
    id: `demo-signal-${index}`,
    trade_date: tradeDate,
    code,
    exchange,
    name,
    strategy_version: strategyVersion,
    score,
    formal_state: state,
    breakdown: {
      market_sentiment: 16.5,
      sector_strength: 17.8 - index * 0.5,
      previous_board: 22 - index,
      final_auction: 22.4 - index * 0.8,
      popularity_fund: 8.3 - index * 0.3,
      total: score,
      inputs: {
        candidate: {
          industry,
          previous_limit_days: index + 1,
          board_stat: `${index + 3}天${index + 2}板`,
          reason: `${industry}强势共振`,
          popularity_rank: index + 2,
          popularity_source: "ths-hot-list",
        },
        sector_return_pct: 3.6 - index * 0.4,
      },
      missing_reasons: {},
      coverage_pct: 100,
    },
    final_auction: {
      trade_date: tradeDate,
      source_timestamp: `${tradeDate}T09:25:00+08:00`,
      price: Number(auctionPrice.toFixed(2)),
      previous_close: previousClose,
      limit_up: Number((previousClose * 1.1).toFixed(2)),
      volume: 1_860_000,
      amount: 36_800_000 + index * 8_000_000,
      source: "tencent",
    },
    risk_gate: index === 2 ? "caution" : "passed",
    risk_flags: index === 2 ? ["高位波动放大，限制模拟仓位"] : [],
    created_at: `${tradeDate}T09:25:02+08:00`,
  };
}

const demoSignals = [
  signal(0, "600101", "SH", "演示赢家", 86.7, "triggered", "机器人"),
  signal(1, "002230", "SZ", "高人气持仓", 82.4, "triggered", "算力基础设施"),
  signal(2, "603083", "SH", "等待卖出演示", 78.9, "triggered", "消费电子"),
];

function formalRow(item: AuctionSignal, index: number): AuctionRow {
  const currentPrice = (item.final_auction?.price ?? 10) * (1 + (2.2 - index * 1.4) / 100);
  return {
    signal: item,
    execution_state: index === 0 ? "allow" : index === 1 ? "wait" : "cancel",
    execution_reason: index === 0
      ? "开盘承接与板块强度确认，策略模拟买入"
      : index === 1
        ? "封单稳定性仍需确认"
        : "高位放量转弱，取消参与",
    quote: quote(item.code, item.exchange, item.name, Number(currentPrice.toFixed(2)), 9.7 - index * 2.1, `${tradeDate}T10:07:00+08:00`),
  };
}

function trade(
  item: AuctionSignal,
  state: AuctionSimulatedTrade["state"],
  entryPrice: number,
  options: Partial<AuctionSimulatedTrade> = {},
): AuctionSimulatedTrade {
  return {
    id: `demo-trade-${item.code}`,
    signal_id: item.id,
    strategy_version: strategyVersion,
    code: item.code,
    exchange: item.exchange,
    name: item.name,
    state,
    entry_timestamp: `${tradeDate}T09:31:00+08:00`,
    entry_price: entryPrice,
    highest_price: Math.max(entryPrice, options.highest_price ?? entryPrice * 1.06),
    mark_price: options.mark_price ?? (state === "closed" ? options.exit_price ?? entryPrice * 1.048 : entryPrice * 1.024),
    mark_return_pct: options.mark_return_pct ?? (state === "closed" ? options.return_pct ?? 4.8 : 2.4),
    mark_timestamp: options.mark_timestamp ?? `${tradeDate}T15:00:00+08:00`,
    weakness_confirmations: options.weakness_confirmations ?? 0,
    pending_exit_reason: state === "exit_pending" ? options.pending_exit_reason ?? "两项弱势条件连续确认" : null,
    exit_timestamp: state === "closed" ? options.exit_timestamp ?? `${tradeDate}T14:55:00+08:00` : null,
    exit_price: state === "closed" ? options.exit_price ?? entryPrice * 1.048 : null,
    exit_reason: state === "closed" ? options.exit_reason ?? "T+1 尾盘趋势转弱" : null,
    return_pct: state === "closed" ? options.return_pct ?? 4.8 : null,
    holding_trade_days: options.holding_trade_days ?? (state === "closed" ? 1 : 0),
    last_evaluated_at: `${tradeDate}T15:00:00+08:00`,
    created_at: `${tradeDate}T09:31:01+08:00`,
    updated_at: `${tradeDate}T15:00:01+08:00`,
  };
}

const winner = trade(demoSignals[0], "closed", 10.92, { exit_price: 11.67, return_pct: 6.87 });
const openPosition = trade(demoSignals[1], "open", 14.1);
const exitPending = trade(demoSignals[2], "exit_pending", 17.24, { weakness_confirmations: 2 });
const loser = trade(signal(3, "000980", "SZ", "历史止损样本", 76.2, "triggered", "汽车零部件"), "closed", 8.42, {
  exit_price: 8.08,
  return_pct: -4.04,
  exit_reason: "ATR 硬止损触发",
  holding_trade_days: 2,
});

const observation: AuctionObservation = {
  id: "demo-observation-1",
  target_trade_date: targetTradeDate,
  source_trade_date: tradeDate,
  strategy_version: strategyVersion,
  candidate: {
    code: "002371",
    exchange: "SZ",
    name: "人气观察标的",
    priority: 1,
    sources: ["ths_hot_rank", "limit_up"],
    industry: "存储系统",
    reason: "同花顺热榜与涨停池交叉命中",
    popularity_rank: 3,
    popularity_score: 8.6,
    popularity_rank_change: 5,
    popularity_change_pct: 6.2,
    popularity_source: "ths-hot-list",
    previous_limit_days: 3,
    board_stat: "5天4板",
  },
  score: 81.6,
  tier: "core",
  breakdown: {
    board_acceptance: 27,
    sector_theme: 21.5,
    popularity_fund: 18.1,
    market_sentiment: 13,
    dragon_tiger_adjustment: 2,
    total: 81.6,
    coverage_pct: 100,
    missing_reasons: {},
  },
  risk_gate: "passed",
  risk_flags: [],
  dragon_tiger_state: "verified_listed",
  evidence: { dragon_tiger: { conclusion: "机构与活跃席位同向" } },
  created_at: `${tradeDate}T15:05:00+08:00`,
  updated_at: `${tradeDate}T15:05:00+08:00`,
};

function previewPayload(): AuctionRankingPayload {
  return {
    data: {
      strategy_version: strategyVersion,
      phase: "auction_preview",
      view_mode: "preview",
      target_trade_date: tradeDate,
      review_trade_date: null,
      review_rows: [],
      trade_rows: [],
      observation_rows: [{
        observation: { ...observation, target_trade_date: tradeDate },
        quote: quote(observation.candidate.code, observation.candidate.exchange, observation.candidate.name, 18.62, 6.52, `${tradeDate}T09:18:00+08:00`),
      }],
      rows: [],
      warnings: [],
    },
    updated_at: `${tradeDate}T09:18:00+08:00`,
    phase: "auction_preview",
    recommended_poll_ms: 1_000,
    degraded: false,
    last_error: null,
  };
}

function formalPayload(): AuctionRankingPayload {
  return {
    data: {
      strategy_version: strategyVersion,
      phase: "early_intraday",
      view_mode: "formal",
      target_trade_date: tradeDate,
      review_trade_date: null,
      review_rows: [],
      trade_rows: [],
      observation_rows: [],
      rows: demoSignals.map(formalRow),
      warnings: [],
    },
    updated_at: `${tradeDate}T10:07:00+08:00`,
    phase: "early_intraday",
    recommended_poll_ms: 1_000,
    degraded: false,
    last_error: null,
  };
}

function orderPayload(): AuctionRankingPayload {
  const row = formalRow(demoSignals[0], 0);
  return {
    data: {
      strategy_version: strategyVersion,
      phase: "auction_final",
      view_mode: "formal",
      target_trade_date: tradeDate,
      review_trade_date: null,
      review_rows: [],
      trade_rows: [],
      observation_rows: [],
      rows: [{
        ...row,
        execution_state: "pending_order",
        execution_reason: "09:25 正式信号成立，已生成模拟挂单，等待开盘成交确认",
        quote: quote(row.signal.code, row.signal.exchange, row.signal.name, row.signal.final_auction?.price ?? 10.92, 9.2, `${tradeDate}T09:25:02+08:00`),
      }],
      warnings: [],
    },
    updated_at: `${tradeDate}T09:25:02+08:00`,
    phase: "auction_final",
    recommended_poll_ms: 1_000,
    degraded: false,
    last_error: null,
  };
}

function holdingPayload(): AuctionRankingPayload {
  const row = formalRow(demoSignals[1], 1);
  return {
    data: {
      strategy_version: strategyVersion,
      phase: "early_intraday",
      view_mode: "formal",
      target_trade_date: tradeDate,
      review_trade_date: null,
      review_rows: [],
      trade_rows: [openPosition],
      observation_rows: [],
      rows: [{
        ...row,
        execution_state: "allow",
        execution_reason: "开盘承接与可成交性确认，模拟买入已记录",
        trade: openPosition,
      }],
      warnings: [],
    },
    updated_at: `${tradeDate}T10:07:00+08:00`,
    phase: "early_intraday",
    recommended_poll_ms: 4_000,
    degraded: false,
    last_error: null,
  };
}

function closedPayload(): AuctionRankingPayload {
  const trades = [winner, openPosition, exitPending, loser];
  return {
    data: {
      strategy_version: strategyVersion,
      phase: "closed",
      view_mode: "review",
      target_trade_date: targetTradeDate,
      review_trade_date: tradeDate,
      review_rows: demoSignals.map((item, index) => ({
        ...formalRow(item, index),
        quote: quote(item.code, item.exchange, item.name, [11.67, 14.44, 16.82][index], [6.87, 2.41, -2.44][index], `${tradeDate}T15:00:00+08:00`),
        trade: trades[index],
      })),
      trade_rows: trades,
      observation_rows: [{ observation, quote: null }],
      rows: [],
      warnings: [],
    },
    updated_at: `${tradeDate}T15:05:00+08:00`,
    phase: "closed",
    recommended_poll_ms: 300_000,
    degraded: false,
    last_error: null,
  };
}

export function auctionStagePreview(phase: AuctionDemoPhase): AuctionRankingPayload {
  if (phase === "preview") return previewPayload();
  if (phase === "order") return orderPayload();
  if (phase === "holding") return holdingPayload();
  if (phase === "sold") return closedPayload();
  if (phase === "formal") return formalPayload();
  return closedPayload();
}

export function auctionPerformancePreview(): AuctionPerformancePayload {
  const openTrades = closedPayload().data.trade_rows.filter((trade) => trade.state !== "closed");
  const closedTradeSeeds = closedPayload().data.trade_rows.filter((trade) => trade.state === "closed");
  const closedTrades = Array.from({ length: 34 }, (_, index) => {
    const seed = closedTradeSeeds[index % closedTradeSeeds.length];
    return {
      ...seed,
      id: `demo-closed-trade-${index + 1}`,
      signal_id: `demo-closed-signal-${index + 1}`,
    };
  });
  return {
    strategy_version: strategyVersion,
    formal_signal_count: 48,
    triggered_signal_count: 39,
    execution_sample_count: 34,
    baseline_sample_count: 39,
    covered_trade_days: 12,
    ready: true,
    minimum_samples: 30,
    minimum_trade_days: 10,
    win_rate_1d: 55.88,
    win_rate_3d: 58.82,
    win_rate_5d: 57.14,
    baseline_win_rate_1d: 48.72,
    average_return_1d: 1.18,
    median_return_1d: 0.72,
    average_return_3d: 2.14,
    average_return_5d: 2.46,
    average_max_favorable_1d: 5.42,
    average_max_adverse_1d: -2.31,
    daily_equal_weight_win_rate: 57.4,
    next_day_limit_up_rate: 17.65,
    execution_coverage_pct: 87.18,
    cancel_count: 4,
    untradeable_count: 1,
    missed_opportunity_rate: 8.33,
    maximum_drawdown_pct: 7.2,
    completed_trade_count: 34,
    closed_trades: closedTrades,
    open_trade_count: openTrades.length,
    open_trades: openTrades,
    trade_win_rate: 58.82,
    average_trade_return: 2.06,
    average_open_return: 2.4,
    trade_maximum_drawdown_pct: 6.38,
  };
}

export function auctionDetailPreview(code: string): AuctionDetailPayload {
  const reviewRow = closedPayload().data.review_rows.find((item) => item.signal.code === code);
  const row = reviewRow
    ?? formalPayload().data.rows.find((item) => item.signal.code === code)
    ?? closedPayload().data.review_rows[0];
  return {
    signal: row.signal,
    execution_events: [],
    outcome: null,
    simulated_trade: reviewRow?.trade ?? null,
    trade_events: [],
  };
}

export function auctionObservationDetailPreview(code: string): AuctionObservationDetailPayload {
  const item = closedPayload().data.observation_rows.find((row) => row.observation.candidate.code === code)?.observation ?? observation;
  return { observation: item };
}
