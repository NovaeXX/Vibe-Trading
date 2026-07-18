import { describe, expect, it } from "vitest";

import type { KlineBar } from "../../lib/api";
import { sanitizeKlineBars } from "./klineValidation";

const validBar: KlineBar = {
  timestamp: "2026-07-18T15:00:00+08:00",
  open: 10,
  high: 11,
  low: 9.5,
  close: 10.5,
  volume: 1000,
  amount: 10_000,
};

describe("sanitizeKlineBars", () => {
  it("keeps only bars with a valid date, finite prices, legal ranges, and non-negative volume", () => {
    expect(sanitizeKlineBars([
      validBar,
      { ...validBar, timestamp: "invalid" },
      { ...validBar, high: 8 },
      { ...validBar, low: 12 },
      { ...validBar, volume: -1 },
      { ...validBar, close: Number.NaN },
      { ...validBar, amount: Number.POSITIVE_INFINITY },
    ])).toEqual([validBar]);
  });
});
