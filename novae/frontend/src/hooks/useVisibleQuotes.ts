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
    sparklineCodes,
    loadQuotes = getLiveQuotes,
    loadSparklines = getSparklines,
    refreshIntervalMs = 30_000,
  }: {
    sparklineCodes?: string[];
    loadQuotes?: LiveQuoteLoader;
    loadSparklines?: SparklineLoader;
    refreshIntervalMs?: number;
  } = {},
): VisibleQuoteState {
  const quoteSignature = useMemo(
    () => [...new Set(codes)].slice(0, 100).join(","),
    [codes],
  );
  const sparklineSignature = useMemo(
    () => [...new Set(sparklineCodes ?? codes)].slice(0, 30).join(","),
    [codes, sparklineCodes],
  );
  const [quotes, setQuotes] = useState<Record<string, MarketQuote>>({});
  const [sparklines, setSparklines] = useState<Record<string, SparklinePoint[]>>({});
  const [quotesRefreshing, setQuotesRefreshing] = useState(false);
  const [sparklinesRefreshing, setSparklinesRefreshing] = useState(false);
  const quoteAbortRef = useRef<AbortController | null>(null);
  const sparklineAbortRef = useRef<AbortController | null>(null);

  const loadQuoteBatch = useCallback(async () => {
    const quoteCodes = quoteSignature ? quoteSignature.split(",") : [];
    if (quoteCodes.length === 0) return;
    quoteAbortRef.current?.abort();
    const controller = new AbortController();
    quoteAbortRef.current = controller;
    setQuotesRefreshing(true);
    try {
      const result = await loadQuotes(quoteCodes, { signal: controller.signal });
      setQuotes((current) => {
        const next = { ...current };
        for (const quote of result.quotes) next[quote.code] = quote;
        return next;
      });
    } catch {
      // Ranking data remains usable when the live quote overlay is unavailable.
    } finally {
      if (!controller.signal.aborted) setQuotesRefreshing(false);
    }
  }, [loadQuotes, quoteSignature]);

  const loadSparklineBatch = useCallback(async () => {
    const lineCodes = sparklineSignature ? sparklineSignature.split(",") : [];
    if (lineCodes.length === 0) return;
    sparklineAbortRef.current?.abort();
    const controller = new AbortController();
    sparklineAbortRef.current = controller;
    setSparklinesRefreshing(true);
    try {
      const result = await loadSparklines(lineCodes, { signal: controller.signal });
      setSparklines((current) => {
        const next = { ...current };
        for (const series of result.series) next[series.code] = series.points;
        return next;
      });
    } catch {
      // The table can still show live prices when mini charts are unavailable.
    } finally {
      if (!controller.signal.aborted) setSparklinesRefreshing(false);
    }
  }, [loadSparklines, sparklineSignature]);

  useEffect(() => {
    void loadQuoteBatch();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadQuoteBatch();
    }, refreshIntervalMs);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") void loadQuoteBatch();
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      quoteAbortRef.current?.abort();
    };
  }, [loadQuoteBatch, refreshIntervalMs]);

  useEffect(() => {
    void loadSparklineBatch();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadSparklineBatch();
    }, refreshIntervalMs);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") void loadSparklineBatch();
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      sparklineAbortRef.current?.abort();
    };
  }, [loadSparklineBatch, refreshIntervalMs]);

  return {
    quotes,
    sparklines,
    refreshing: quotesRefreshing || sparklinesRefreshing,
  };
}
