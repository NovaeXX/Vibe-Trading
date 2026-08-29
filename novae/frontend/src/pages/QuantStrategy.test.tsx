import { readFileSync } from "node:fs";

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { QuantDashboard } from "../lib/api";
import { QuantStrategyPage } from "./QuantStrategy";

const styles = readFileSync("src/styles.css", "utf8");

function cssRules(selector: string) {
  const escapedSelector = selector.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&");
  return [...styles.matchAll(new RegExp(escapedSelector + "\\s*\\{([^}]*)\\}", "gs"))]
    .map((match) => match[1])
    .join("\n");
}


const fixture: QuantDashboard = {
  simulation: true,
  strategyVersion: "a-stock-enhanced-v2.0.0",
  accounts: [
    { account: "rsi", cash: "98000.00", initialCash: "100000.00", equity: "101000.00", positionCount: 1, maxPositions: 10, dailyEntryCount: 1, maxDailyEntries: 2, industryPositionCounts: { 银行: 1 } },
    { account: "market_stabilization", cash: "100000.00", initialCash: "100000.00", equity: "100000.00", positionCount: 0, maxPositions: 10, dailyEntryCount: 0, maxDailyEntries: 2, industryPositionCounts: {} },
    { account: "composite_69", cash: "100000.00", initialCash: "100000.00", equity: "100000.00", positionCount: 0, maxPositions: 10, dailyEntryCount: 0, maxDailyEntries: 2, industryPositionCounts: {} },
  ],
  candidates: [],
  buyIntents: [],
  positions: [],
  pendingExits: [{
    id: "exit-1", candidateId: "candidate-1", lotId: "lot-1", account: "rsi",
    fullCode: "600000.SH", side: "sell", state: "deferred_exit",
    requestedQuantity: 100, triggerAt: "2026-08-25T15:00:00+08:00",
    reason: "STOP_LOSS:LIMIT_DOWN_LOCKED", updatedAt: "2026-08-25T15:00:00+08:00",
  }],
  trades: [],
  performance: { netValue: "1.010000", maxDrawdown: "0.020000", realizedWinRate: "0.500000", realizedTrades: 2, pendingExitCount: 1, pluginCoverage: "1.000000", fallbackCoverage: "0.000000", asOf: "2026-08-25" },
  sourceHealth: { state: "healthy", pluginLastBatchAt: "2026-08-25T15:00:00+08:00", wsLastEventAt: "2026-08-25T14:59:59+08:00", droppedCount: 0, timestampRegressions: 0, restBackfillRequired: false, fallbackActive: false, securityMasterSnapshotId: "snapshot-1", level2State: "available", level2LastBatchAt: "2026-08-25T14:59:58+08:00" },
  updatedAt: "2026-08-25T15:00:00+08:00",
};


describe("QuantStrategyPage", () => {
  it("shows simulation, source and deferred-exit states without calling them trades", async () => {
    render(<QuantStrategyPage loadDashboard={() => Promise.resolve(fixture)} />);
    expect(await screen.findByRole("heading", { name: "A股量化模拟" })).toBeInTheDocument();
    expect(screen.getByText("模拟交易，不代表真实持仓")).toBeInTheDocument();
    expect(screen.getByText("同花顺插件已连接")).toBeInTheDocument();
    expect(screen.getByText("跌停受阻，等待可成交日")).toBeInTheDocument();
    expect(screen.queryByText("已卖出")).not.toBeInTheDocument();
  });

  it("shows fallback without pretending plugin-only factors are live", async () => {
    render(<QuantStrategyPage loadDashboard={() => Promise.resolve({
      ...fixture,
      sourceHealth: { ...fixture.sourceHealth, state: "degraded", fallbackActive: true },
    })} />);
    expect(await screen.findByText("当前使用备用行情")).toBeInTheDocument();
    expect(screen.getByText("竞价 / Level2 暂不可用")).toBeInTheDocument();
  });

  it("keeps every primary quant section from collapsing inside the mobile scroller", () => {
    for (const selector of [
      ".quant-heading",
      ".quant-source-health",
      ".quant-account-grid",
      ".quant-strategy-table",
      ".quant-performance",
    ]) {
      expect(cssRules(selector)).toContain("flex: 0 0 auto");
    }
  });
});
