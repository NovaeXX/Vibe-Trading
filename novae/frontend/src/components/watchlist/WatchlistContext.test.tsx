import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  WatchlistProvider,
  useWatchlist,
  type WatchlistSyncApi,
} from "./WatchlistContext";

const stock = {
  code: "600001",
  exchange: "SH" as const,
  name: "甲公司",
  score: 72,
  confidence: 81,
  risk_gate: "caution" as const,
  sector: "半导体",
  dimension_scores: { fund_flow: 65 },
  quote: {
    code: "600001",
    exchange: "SH",
    name: "甲公司",
    price: 12,
    pct: 2,
    volume: null,
    amount: 500000000,
    turnover: 2,
    market_cap: 10000000000,
    timestamp: "2026-07-10T15:00:00+08:00",
  },
};

const offlineApi: WatchlistSyncApi = {
  read: vi.fn().mockRejectedValue(new Error("offline")),
  add: vi.fn().mockRejectedValue(new Error("offline")),
  remove: vi.fn().mockRejectedValue(new Error("offline")),
};

function Harness() {
  const watchlist = useWatchlist();
  return (
    <div>
      <span>{watchlist.isWatched(stock.code) ? "已关注" : "未关注"}</span>
      <button type="button" onClick={() => watchlist.toggle(stock, "radar")}>切换关注</button>
    </div>
  );
}

describe("WatchlistProvider", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.clearAllMocks();
  });

  it("keeps local changes when server sync is unavailable and restores them", async () => {
    const user = userEvent.setup();
    const first = render(<WatchlistProvider api={offlineApi}><Harness /></WatchlistProvider>);

    await user.click(screen.getByRole("button", { name: "切换关注" }));
    expect(screen.getByText("已关注")).toBeInTheDocument();
    expect(window.localStorage.getItem("novae:watchlist:v1")).toContain("600001");

    first.unmount();
    render(<WatchlistProvider api={offlineApi}><Harness /></WatchlistProvider>);

    expect(screen.getByText("已关注")).toBeInTheDocument();
  });
});
