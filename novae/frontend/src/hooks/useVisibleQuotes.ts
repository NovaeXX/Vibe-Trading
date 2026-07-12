import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  getLiveQuotes,
  getSparklines,
  type LiveQuoteLoader,
  type MarketQuote,
  type SparklineLoader,
  type SparklinePoint,
} from "../lib/api";

interface VisibleQuoteState {
  quotes: Record<string, MarketQuote>;
  sparklines: Record<string, SparklinePoint[]>;
  refreshing: boolean;
}

export function useVisibleQuotes(
  codes: string[],
  {
    loadQuotes = getLiveQuotes,
    loadSparklines = getSparklines,
    refreshIntervalMs = 30_000,
  }: {
    loadQuotes?: LiveQuoteLoader;
    loadSparklines?: SparklineLoader;
    refreshIntervalMs?: number;
  } = {},
): VisibleQuoteState {
  const signature = useMemo(() => [...new Set(codes)].slice(0, 30).join(","), [codes]);
  const [quotes, setQuotes] = useState<Record<string, MarketQuote>>({});
  const [sparklines, setSparklines] = useState<Record<string, SparklinePoint[]>>({});
  const [refreshing, setRefreshing] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    const requested = signature ? signature.split(",") : [];
    if (requested.length === 0) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setRefreshing(true);
    try {
      const [quoteResult, sparklineResult] = await Promise.allSettled([
        loadQuotes(requested, { signal: controller.signal }),
        loadSparklines(requested, { signal: controller.signal }),
      ]);
      if (quoteResult.status === "fulfilled") {
        setQuotes((current) => {
          const next = { ...current };
          for (const quote of quoteResult.value.quotes) next[quote.code] = quote;
          return next;
        });
      }
      if (sparklineResult.status === "fulfilled") {
        setSparklines((current) => {
          const next = { ...current };
          for (const series of sparklineResult.value.series) next[series.code] = series.points;
          return next;
        });
      }
    } finally {
      if (!controller.signal.aborted) setRefreshing(false);
    }
  }, [loadQuotes, loadSparklines, signature]);

  useEffect(() => {
    void load();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, refreshIntervalMs);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      abortRef.current?.abort();
    };
  }, [load, refreshIntervalMs]);

  return { quotes, sparklines, refreshing };
}
