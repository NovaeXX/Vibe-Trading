import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { LiveQuoteBatch, SparklineBatch } from "../lib/api";
import { useVisibleQuotes } from "./useVisibleQuotes";

const meta = {
  source: "tencent",
  as_of: "2026-07-15T10:00:00+08:00",
  trade_date: "2026-07-15",
  market_phase: "intraday" as const,
  cache_state: "fresh" as const,
  warnings: [],
};

describe("useVisibleQuotes", () => {
  it("loads quotes for the full ranking while limiting sparklines to visible rows", async () => {
    const codes = Array.from({ length: 40 }, (_, index) => String(index + 1).padStart(6, "0"));
    const quoteResult: LiveQuoteBatch = {
      meta,
      requested_count: codes.length,
      quotes: [],
      missing_symbols: [],
    };
    const sparklineResult: SparklineBatch = {
      meta,
      requested_count: 2,
      series: [],
      missing_symbols: [],
    };
    const loadQuotes = vi.fn().mockResolvedValue(quoteResult);
    const loadSparklines = vi.fn().mockResolvedValue(sparklineResult);

    const { rerender } = renderHook(
      ({ visibleCodes }) => useVisibleQuotes(codes, {
        sparklineCodes: visibleCodes,
        loadQuotes,
        loadSparklines,
        refreshIntervalMs: 600000,
      }),
      { initialProps: { visibleCodes: codes.slice(10, 12) } },
    );

    await waitFor(() => expect(loadQuotes).toHaveBeenCalledTimes(1));
    expect(loadQuotes.mock.calls[0][0]).toHaveLength(40);
    expect(loadSparklines.mock.calls[0][0]).toEqual(codes.slice(10, 12));

    rerender({ visibleCodes: codes.slice(20, 22) });
    await waitFor(() => expect(loadSparklines).toHaveBeenCalledTimes(2));
    expect(loadQuotes).toHaveBeenCalledTimes(1);
    expect(loadSparklines.mock.calls[1][0]).toEqual(codes.slice(20, 22));
  });
});
