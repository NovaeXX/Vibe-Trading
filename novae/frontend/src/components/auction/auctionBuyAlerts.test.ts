import { describe, expect, it } from "vitest";

import type { AuctionRankingPayload } from "../../lib/auctionApi";
import {
  AUCTION_ALERT_DISMISSALS_STORAGE_KEY,
  collectAuctionBuyAlerts,
  dismissAuctionAlert,
  readDismissedAuctionAlerts,
} from "./auctionBuyAlerts";

function payload(): AuctionRankingPayload {
  const baseSignal = {
    id: "signal-auction",
    trade_date: "2026-08-13",
    code: "600001",
    exchange: "SH" as const,
    name: "竞价先锋",
    strategy_version: "auction-board-v1.5.0",
    score: 72,
    formal_state: "triggered" as const,
    breakdown: {
      market_sentiment: 14,
      sector_strength: 12,
      previous_board: 16,
      final_auction: 20,
      popularity_fund: 10,
      total: 72,
      inputs: {},
      missing_reasons: {},
    },
    final_auction: {
      trade_date: "2026-08-13",
      source_timestamp: "2026-08-13T09:25:00+08:00",
      price: 10.25,
      previous_close: 9.5,
      limit_up: 10.45,
      volume: 1_000_000,
      amount: 10_250_000,
      source: "test",
    },
    risk_gate: "passed" as const,
    risk_flags: [],
    created_at: "2026-08-13T09:25:01+08:00",
  };
  const quote = {
    code: "600001",
    exchange: "SH" as const,
    name: "竞价先锋",
    price: 10.38,
    pct: 9.26,
    volume: 153_200,
    amount: 1_590_216,
    turnover: 2.8,
    timestamp: "2026-08-13T09:30:12+08:00",
  };
  return {
    data: {
      strategy_version: "auction-board-v1.5.0",
      phase: "early_intraday",
      view_mode: "formal",
      target_trade_date: "2026-08-13",
      review_trade_date: null,
      review_rows: [],
      trade_rows: [],
      observation_rows: [],
      rows: [
        { signal: baseSignal, execution_state: "allow", execution_reason: "开盘成交确认", quote },
        {
          signal: {
            ...baseSignal,
            id: "signal-intraday",
            code: "000001",
            exchange: "SZ",
            name: "盘中先锋",
            formal_state: "weak",
            final_auction: { ...baseSignal.final_auction, price: 12.1 },
          },
          execution_state: "allow",
          execution_reason: "盘中强势二次确认",
          quote: { ...quote, code: "000001", exchange: "SZ", name: "盘中先锋", price: 12.66 },
        },
        {
          signal: { ...baseSignal, id: "signal-wait", code: "600002", name: "等待股票" },
          execution_state: "wait",
          execution_reason: "等待确认",
          quote,
        },
        {
          signal: { ...baseSignal, id: "signal-pending", code: "600003", name: "挂单股票" },
          execution_state: "pending_order",
          execution_reason: "已挂单",
          quote: null,
        },
      ],
      warnings: [],
    },
    updated_at: "2026-08-13T09:30:12+08:00",
    phase: "early_intraday",
    recommended_poll_ms: 4_000,
    degraded: false,
    last_error: null,
  };
}

describe("auction buy alerts", () => {
  it("collects every bought signal and preserves its trigger-specific price", () => {
    const alerts = collectAuctionBuyAlerts(payload().data);

    expect(alerts).toHaveLength(2);
    expect(alerts.find((alert) => alert.signalId === "signal-auction")).toMatchObject({
      key: "2026-08-13:signal-auction",
      triggerLabel: "集合竞价确认",
      priceLabel: "挂单价",
      price: 10.25,
    });
    expect(alerts.find((alert) => alert.signalId === "signal-intraday")).toMatchObject({
      key: "2026-08-13:signal-intraday",
      triggerLabel: "盘中买入",
      priceLabel: "买入价",
      price: 12.66,
    });
  });

  it("keeps an existing simulated trade visible even if the latest state is no longer allow", () => {
    const source = payload();
    source.data.rows[0] = {
      ...source.data.rows[0],
      execution_state: "wait",
      trade: {
        id: "trade-1",
        signal_id: "signal-auction",
        strategy_version: "auction-board-v1.5.0",
        code: "600001",
        exchange: "SH",
        name: "竞价先锋",
        state: "open",
        entry_timestamp: "2026-08-13T09:30:12+08:00",
        entry_price: 10.36,
        highest_price: 10.4,
        mark_price: null,
        mark_return_pct: null,
        mark_timestamp: null,
        weakness_confirmations: 0,
        pending_exit_reason: null,
        exit_timestamp: null,
        exit_price: null,
        exit_reason: null,
        return_pct: null,
        holding_trade_days: 0,
        last_evaluated_at: null,
        created_at: "2026-08-13T09:30:12+08:00",
        updated_at: "2026-08-13T09:30:12+08:00",
      },
    };

    expect(collectAuctionBuyAlerts(source.data)[0]).toMatchObject({
      stateLabel: "模拟持仓中",
      triggeredAt: "2026-08-13T09:30:12+08:00",
    });
  });

  it("tolerates broken storage and caps remembered dismissals", () => {
    const values = Array.from({ length: 205 }, (_, index) => `signal-${index}`);
    const storage = {
      getItem: () => storage.value,
      setItem: (_key: string, value: string) => { storage.value = value; },
      value: "not-json",
    };
    expect(readDismissedAuctionAlerts(storage)).toEqual([]);

    values.forEach((key) => dismissAuctionAlert(storage, key));

    const remembered = JSON.parse(storage.value) as string[];
    expect(remembered).toHaveLength(200);
    expect(remembered.at(-1)).toBe("signal-204");
    expect(AUCTION_ALERT_DISMISSALS_STORAGE_KEY).toBe("novae:auction-buy-alert-dismissals:v1");
  });
});
