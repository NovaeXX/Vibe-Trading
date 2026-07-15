import { describe, expect, it } from "vitest";

import type { KlineBar } from "../../lib/api";
import { calculateMovingAverage, MOVING_AVERAGE_PERIODS } from "./klineMath";

function makeBars(closes: number[]): KlineBar[] {
  return closes.map((close, index) => ({
    timestamp: `2026-01-${String(index + 1).padStart(2, "0")}T15:00:00+08:00`,
    open: close - 0.5,
    high: close + 1,
    low: close - 1,
    close,
    volume: 1_000 + index,
    amount: null,
  }));
}

describe("klineMath", () => {
  it("uses the six expected daily moving-average periods", () => {
    expect(MOVING_AVERAGE_PERIODS).toEqual([5, 10, 20, 30, 60, 200]);
  });

  it("returns gaps until a complete window exists and then rolls forward", () => {
    expect(calculateMovingAverage(makeBars([10, 11, 12, 13, 14]), 3)).toEqual([
      null,
      null,
      11,
      12,
      13,
    ]);
  });
});
