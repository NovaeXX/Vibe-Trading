import { useCallback, useEffect, useRef, useState } from "react";

import type { AuctionLoader, AuctionRankingPayload } from "../lib/api";
import { pollingDelay } from "./auctionBoardModel";

export function useAuctionSnapshot(loadAuction: AuctionLoader) {
  const [snapshot, setSnapshot] = useState<AuctionRankingPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snapshotRef = useRef<AuctionRankingPayload | null>(null);
  const requestSequenceRef = useRef(0);
  const refreshingRef = useRef(false);

  const readSnapshot = useCallback(async (signal?: AbortSignal) => {
    const requestSequence = ++requestSequenceRef.current;
    const result = await loadAuction({ signal });
    if (requestSequence !== requestSequenceRef.current) return null;
    snapshotRef.current = result;
    setSnapshot(result);
    setError(result.last_error);
    return result;
  }, [loadAuction]);

  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;
    let controller: AbortController | null = null;
    const schedule = (delay: number) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void poll(), delay);
    };
    const poll = async () => {
      if (disposed || document.visibilityState !== "visible") return;
      if (refreshingRef.current) {
        schedule(pollingDelay(snapshotRef.current));
        return;
      }
      controller?.abort();
      controller = new AbortController();
      try {
        const result = await readSnapshot(controller.signal);
        if (!disposed) schedule(pollingDelay(result ?? snapshotRef.current));
      } catch (caught) {
        if (controller.signal.aborted || disposed) return;
        setError(caught instanceof Error ? caught.message : "竞价策略请求失败");
        schedule(pollingDelay(snapshotRef.current));
      } finally {
        if (!disposed) setLoading(false);
      }
    };
    const handleVisibility = () => {
      if (document.visibilityState === "visible") {
        window.clearTimeout(timer);
        void poll();
      }
    };
    void poll();
    document.addEventListener("visibilitychange", handleVisibility);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      controller?.abort();
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [readSnapshot]);

  const refreshSnapshot = useCallback(async () => {
    refreshingRef.current = true;
    setRefreshing(true);
    try {
      return await readSnapshot();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "竞价策略刷新失败");
      return null;
    } finally {
      refreshingRef.current = false;
      setRefreshing(false);
      setLoading(false);
    }
  }, [readSnapshot]);

  return { snapshot, loading, refreshing, error, refreshSnapshot };
}
