import { describe, expect, it } from "vitest";

import { auctionSignalLabel } from "./auctionBoardModel";


describe("auction signal labels", () => {
  it("keeps the frozen 09:25 state independent from intraday execution", () => {
    expect(auctionSignalLabel("weak")).toBe("强度不足");
    expect(auctionSignalLabel("triggered")).toBe("正式触发");
  });
});
