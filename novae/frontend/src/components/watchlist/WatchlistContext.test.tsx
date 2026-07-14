import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  instrumentKey,
  readWatchlistV2,
  WATCHLIST_STORAGE_KEY,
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

function CrossMarketHarness() {
  const watchlist = useWatchlist();
  return (
    <div>
      <span>{watchlist.entries.map((entry) => instrumentKey(entry)).join(",")}</span>
      <button type="button" onClick={() => watchlist.toggle({ ...stock, market: "US", symbol: "7203", name: "Toyota US" }, "radar")}>添加美股</button>
      <button type="button" onClick={() => watchlist.toggle({ ...stock, market: "JP", symbol: "7203", name: "Toyota JP" }, "radar")}>添加日股</button>
    </div>
  );
}

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((next) => {
    resolve = next;
  });
  return { promise, resolve };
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
    expect(window.localStorage.getItem(WATCHLIST_STORAGE_KEY)).toContain("600001");

    first.unmount();
    render(<WatchlistProvider api={offlineApi}><Harness /></WatchlistProvider>);

    expect(screen.getByText("已关注")).toBeInTheDocument();
  });

  it("migrates v1 A-share entries only before v2 exists, so a later v2 deletion does not revive them", () => {
    window.localStorage.setItem("novae:watchlist:v1", JSON.stringify([{
      code: "600000",
      exchange: "SH",
      name: "浦发银行",
      addedAt: "2026-07-15T00:00:00Z",
      snapshot: { source: "radar" },
    }]));

    const first = readWatchlistV2();
    const second = readWatchlistV2();

    expect(first).toEqual(second);
    expect(first).toEqual([expect.objectContaining({
      market: "A",
      symbol: "600000",
      name: "浦发银行",
      exchange: "SH",
      snapshot: { source: "radar" },
    })]);
    expect(window.localStorage.getItem("novae:watchlist:v1")).toContain("600000");
    expect(window.localStorage.getItem(WATCHLIST_STORAGE_KEY)).toContain("\"market\":\"A\"");

    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, "[]");
    expect(readWatchlistV2()).toEqual([]);
  });

  it("migrates legacy pending operations to v2 with the A market and continues synchronizing them", async () => {
    window.localStorage.setItem("novae:watchlist-pending:v1", JSON.stringify([{
      action: "add",
      code: "600001",
      name: "甲公司",
    }]));
    const api: WatchlistSyncApi = {
      read: vi.fn().mockResolvedValue({ market: "A", name: "默认自选", items: [] }),
      add: vi.fn().mockResolvedValue({
        market: "A",
        symbol: "600001",
        name: "甲公司",
        added_at: "2026-07-15T00:00:00Z",
      }),
      remove: vi.fn().mockResolvedValue(undefined),
    };

    const first = render(<WatchlistProvider api={api}><Harness /></WatchlistProvider>);

    await waitFor(() => expect(api.add).toHaveBeenCalledWith({
      market: "A",
      symbol: "600001",
      name: "甲公司",
    }));
    expect(window.localStorage.getItem("novae:watchlist-pending:v1")).toContain("600001");
    expect(window.localStorage.getItem("novae:watchlist-pending:v2")).toBe("[]");

    first.unmount();
    render(<WatchlistProvider api={api}><Harness /></WatchlistProvider>);
    await waitFor(() => expect(api.read).toHaveBeenCalledTimes(2));
    expect(api.add).toHaveBeenCalledTimes(1);
  });

  it("keeps US and JP items with the same symbol separate through local and server merges", async () => {
    const user = userEvent.setup();
    const api: WatchlistSyncApi = {
      read: vi.fn().mockResolvedValue({
        market: "A",
        name: "默认自选",
        items: [
          { market: "US", symbol: "7203", name: "Toyota US", added_at: "2026-07-15T00:00:00Z" },
          { market: "JP", symbol: "7203", name: "Toyota JP", added_at: "2026-07-15T00:00:00Z" },
        ],
      }),
      add: vi.fn().mockResolvedValue(undefined),
      remove: vi.fn().mockResolvedValue(undefined),
    };
    render(<WatchlistProvider api={api}><CrossMarketHarness /></WatchlistProvider>);

    await waitFor(() => expect(screen.getByText("US:7203,JP:7203")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "添加美股" }));
    await user.click(screen.getByRole("button", { name: "添加日股" }));

    expect(screen.getByText("US:7203,JP:7203")).toBeInTheDocument();
  });

  it("does not merge a stale server read after a local removal and then resynchronizes", async () => {
    window.localStorage.setItem(WATCHLIST_STORAGE_KEY, JSON.stringify([{
      market: "A",
      symbol: "600001",
      code: "600001",
      exchange: "SH",
      name: "甲公司",
      addedAt: "2026-07-15T00:00:00Z",
    }]));
    const firstRead = deferred<{ market: "A"; name: string; items: Array<{
      market: "A";
      symbol: string;
      name: string;
      added_at: string;
    }> }>();
    const api: WatchlistSyncApi = {
      read: vi.fn()
        .mockReturnValueOnce(firstRead.promise)
        .mockResolvedValueOnce({ market: "A", name: "默认自选", items: [] }),
      add: vi.fn().mockResolvedValue(undefined),
      remove: vi.fn().mockResolvedValue(undefined),
    };
    const user = userEvent.setup();
    render(<WatchlistProvider api={api}><Harness /></WatchlistProvider>);

    await waitFor(() => expect(api.read).toHaveBeenCalledTimes(1));
    expect(screen.getByText("已关注")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "切换关注" }));
    expect(screen.getByText("未关注")).toBeInTheDocument();

    firstRead.resolve({
      market: "A",
      name: "默认自选",
      items: [{ market: "A", symbol: "600001", name: "甲公司", added_at: "2026-07-15T00:00:00Z" }],
    });

    await waitFor(() => expect(api.read).toHaveBeenCalledTimes(2));
    expect(api.remove).toHaveBeenCalledWith({ market: "A", symbol: "600001" });
    expect(screen.getByText("未关注")).toBeInTheDocument();
  });
});
