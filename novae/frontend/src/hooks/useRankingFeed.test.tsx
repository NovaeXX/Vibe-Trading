import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useRankingFeed } from "./useRankingFeed";

const meta = {
  source: "tencent",
  as_of: "2026-07-15T10:00:00+08:00",
  trade_date: "2026-07-15",
  market_phase: "intraday" as const,
  cache_state: "fresh" as const,
  warnings: [],
};

interface TestRow {
  code: string;
  rank: number;
  score: number;
}

interface TestRanking {
  meta: typeof meta;
  rows: TestRow[];
}

describe("useRankingFeed", () => {
  it("applies live polling updates immediately when requested", async () => {
    const first = { meta, rows: [{ code: "600001", rank: 1, score: 50 }] };
    const second = {
      meta: { ...meta, as_of: "2026-07-15T10:00:30+08:00" },
      rows: [{ code: "600001", rank: 1, score: 58 }],
    };
    let resolvePoll: ((value: { data: typeof second; message: null }) => void) | null = null;
    const pollResponse = new Promise<{ data: typeof second; message: null }>((resolve) => {
      resolvePoll = resolve;
    });
    const loader = vi.fn()
      .mockResolvedValueOnce({ data: first, message: null })
      .mockReturnValue(pollResponse);

    const { result } = renderHook(() =>
      useRankingFeed<TestRow, TestRanking>(loader, 600000, {
        applyPollImmediately: true,
      }),
    );

    await waitFor(() => expect(result.current.data?.rows[0].score).toBe(50));
    act(() => document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(loader).toHaveBeenCalledTimes(2));
    await act(async () => {
      resolvePoll?.({ data: second, message: null });
      await pollResponse;
    });
    await waitFor(() => expect(result.current.data?.rows[0].score).toBe(58));
    expect(result.current.pending).toBeNull();
  });
});
