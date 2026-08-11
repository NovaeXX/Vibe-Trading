import { describe, expect, it } from "vitest";

import { auctionSignalLabel, candidatePreviousPattern } from "./auctionBoardModel";


describe("auction signal labels", () => {
  it("keeps the frozen 09:25 state independent from intraday execution", () => {
    expect(auctionSignalLabel("weak")).toBe("强度不足");
    expect(auctionSignalLabel("triggered")).toBe("正式触发");
  });
});

describe("auction candidate board pattern", () => {
  it("uses only a valid board statistic or popularity board tag", () => {
    expect(candidatePreviousPattern({ board_stat: "0天0板", popularity_tag: "8天6板", reason: "铜资源" })).toBe("8天6板");
    expect(candidatePreviousPattern({ board_stat: null, popularity_tag: null, reason: "铜资源" })).toBe("待核验");
  });
});
