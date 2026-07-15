import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiRequest, DataMeta } from "../lib/api";

interface RankingData<Row> {
  meta: DataMeta;
  rows: Row[];
}

interface RankingResponse<Data> {
  data: Data | null;
  message: string | null;
}

interface RankingFeedOptions {
  applyPollImmediately?: boolean;
}

function fingerprint<Row extends { code: string; rank: number }>(
  data: RankingData<Row>,
): string {
  return `${data.meta.as_of}|${data.rows.map((row) => `${row.code}:${row.rank}`).join(",")}`;
}

function changedRows<Row extends { code: string; rank: number }>(
  current: RankingData<Row>,
  next: RankingData<Row>,
): number {
  const currentRanks = new Map(current.rows.map((row) => [row.code, row.rank]));
  return next.rows.filter((row) => currentRanks.get(row.code) !== row.rank).length;
}

export function useRankingFeed<
  Row extends { code: string; rank: number },
  Data extends RankingData<Row>,
>(
  loader: (request?: ApiRequest) => Promise<RankingResponse<Data>>,
  pollIntervalMs: number,
  options: RankingFeedOptions = {},
) {
  const [data, setData] = useState<Data | null>(null);
  const [pending, setPending] = useState<Data | null>(null);
  const [changeCount, setChangeCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dataRef = useRef<Data | null>(null);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(
    async (applyImmediately: boolean) => {
      const requestId = ++requestIdRef.current;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      if (dataRef.current === null) setLoading(true);
      setRefreshing(true);
      try {
        const response = await loader({ signal: controller.signal });
        if (requestId !== requestIdRef.current) return;
        if (!response.data) {
          setError(response.message || "榜单尚未生成");
          return;
        }
        const current = dataRef.current;
        if (
          !current ||
          applyImmediately ||
          fingerprint(current) === fingerprint(response.data)
        ) {
          dataRef.current = response.data;
          setData(response.data);
          setPending(null);
          setChangeCount(0);
        } else {
          setPending(response.data);
          setChangeCount(changedRows(current, response.data));
        }
        setError(null);
      } catch (caught) {
        if (requestId !== requestIdRef.current) return;
        setError(caught instanceof Error ? caught.message : "榜单请求失败");
      } finally {
        if (requestId === requestIdRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [loader],
  );

  useEffect(() => {
    void load(true);
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void load(options.applyPollImmediately === true);
      }
    }, pollIntervalMs);
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        void load(options.applyPollImmediately === true);
      }
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibility);
      abortRef.current?.abort();
    };
  }, [load, options.applyPollImmediately, pollIntervalMs]);

  const applyPending = () => {
    if (!pending) return;
    dataRef.current = pending;
    setData(pending);
    setPending(null);
    setChangeCount(0);
  };

  return {
    data,
    loading,
    refreshing,
    error,
    pending,
    changeCount,
    applyPending,
    refresh: () => load(true),
  };
}
