import { describe, expect, it } from "vitest";

import {
  auctionStagePreview,
  resolveAuctionDemo,
  type AuctionDemoPhase,
} from "./auctionStagePreview";

describe("auction stage preview", () => {
  it.each(["preview", "order", "holding", "sold", "formal", "closed"] as AuctionDemoPhase[])(
    "builds a complete %s preview",
    (phase) => {
      const payload = auctionStagePreview(phase);

      expect(payload.data.strategy_version).toBe("auction-board-v1.4.0");
      expect(payload.updated_at).toBeTruthy();
      expect(payload.data.warnings).toEqual([]);
    },
  );

  it("shows the simulated order, holding, and sold lifecycle explicitly", () => {
    expect(auctionStagePreview("order").data.rows[0]?.execution_state).toBe("pending_order");
    expect(auctionStagePreview("holding").data.rows[0]?.trade?.state).toBe("open");
    expect(auctionStagePreview("sold").data.review_rows.some((row) => row.trade?.state === "closed")).toBe(true);
  });

  it("builds a closed composite with review, observation, and trade records", () => {
    const payload = auctionStagePreview("closed");

    expect(payload.data.view_mode).toBe("review");
    expect(payload.data.review_rows.length).toBeGreaterThanOrEqual(3);
    expect(payload.data.observation_rows.length).toBeGreaterThanOrEqual(1);
    expect(payload.data.trade_rows.map((trade) => trade.state)).toEqual(
      expect.arrayContaining(["open", "exit_pending", "closed"]),
    );
  });

  it("accepts exact demo names only in development", () => {
    expect(resolveAuctionDemo("?auction_demo=closed", true)).toBe("closed");
    expect(resolveAuctionDemo("?auction_demo=other", true)).toBeNull();
    expect(resolveAuctionDemo("?auction_demo=closed", false)).toBeNull();
  });
});
