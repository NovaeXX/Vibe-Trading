import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WatchlistProvider, type WatchlistSyncApi } from "../components/watchlist/WatchlistContext";
import type { LiveQuoteBatch, SparklineBatch } from "../lib/api";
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

    await user.click(screen.getByRole("button", { name: "取消关注 甲公司" }));

    expect(screen.getByText("还没有自选股")).toBeInTheDocument();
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
});
