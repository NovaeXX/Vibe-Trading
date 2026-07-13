import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  ApiError,
  addServerWatchlistItem,
  getServerWatchlist,
  removeServerWatchlistItem,
  type MarketQuote,
  type RiskGate,
  type ServerWatchlist,
  type ServerWatchlistItem,
} from "../../lib/api";

export const WATCHLIST_STORAGE_KEY = "novae:watchlist:v1";
const PENDING_STORAGE_KEY = "novae:watchlist-pending:v1";

export type WatchlistSource = "radar" | "potential";
export type WatchlistSyncState = "checking" | "local" | "syncing" | "synced" | "pending";

export interface WatchableStock {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  score: number;
  confidence: number;
  risk_gate: RiskGate;
  sector: string | null;
  dimension_scores: Record<string, number | null>;
  quote: MarketQuote;
}

export interface WatchlistSnapshot {
  source: WatchlistSource;
  score: number;
  confidence: number;
  riskGate: RiskGate;
  sector: string | null;
  fundFlow: number | null;
  price: number | null;
  pct: number | null;
  marketCap: number | null;
}

export interface WatchlistEntry {
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  addedAt: string;
  snapshot?: WatchlistSnapshot;
}

interface PendingOperation {
  action: "add" | "remove";
  code: string;
  name: string;
}

export interface WatchlistSyncApi {
  read: () => Promise<ServerWatchlist>;
  add: (code: string, name: string) => Promise<ServerWatchlistItem>;
  remove: (code: string) => Promise<void>;
}

interface WatchlistContextValue {
  entries: WatchlistEntry[];
  syncState: WatchlistSyncState;
  pendingCount: number;
  isWatched: (code: string) => boolean;
  toggle: (stock: WatchableStock, source: WatchlistSource) => void;
  remove: (code: string) => void;
  sync: () => Promise<void>;
}

const defaultApi: WatchlistSyncApi = {
  read: getServerWatchlist,
  add: addServerWatchlistItem,
  remove: removeServerWatchlistItem,
};

function readStoredArray<Value>(key: string): Value[] {
  try {
    const value = window.localStorage.getItem(key);
    const parsed = value ? JSON.parse(value) : [];
    return Array.isArray(parsed) ? parsed as Value[] : [];
  } catch {
    return [];
  }
}

function writeStoredArray(key: string, value: unknown[]) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Memory state remains usable when storage is blocked.
  }
}

function inferExchange(code: string): "SH" | "SZ" {
  return code.startsWith("6") ? "SH" : "SZ";
}

const emptyContext: WatchlistContextValue = {
  entries: [],
  syncState: "local",
  pendingCount: 0,
  isWatched: () => false,
  toggle: () => undefined,
  remove: () => undefined,
  sync: async () => undefined,
};

const WatchlistContext = createContext<WatchlistContextValue>(emptyContext);

export function WatchlistProvider({
  children,
  api = defaultApi,
}: {
  children: ReactNode;
  api?: WatchlistSyncApi;
}) {
  const [entries, setEntries] = useState<WatchlistEntry[]>(() =>
    readStoredArray<WatchlistEntry>(WATCHLIST_STORAGE_KEY),
  );
  const [pending, setPending] = useState<PendingOperation[]>(() =>
    readStoredArray<PendingOperation>(PENDING_STORAGE_KEY),
  );
  const [syncState, setSyncState] = useState<WatchlistSyncState>("checking");
  const entriesRef = useRef(entries);
  const pendingRef = useRef(pending);
  const syncingRef = useRef(false);
  const resyncRequestedRef = useRef(false);

  const commitEntries = useCallback((next: WatchlistEntry[]) => {
    entriesRef.current = next;
    setEntries(next);
    writeStoredArray(WATCHLIST_STORAGE_KEY, next);
  }, []);

  const commitPending = useCallback((next: PendingOperation[]) => {
    pendingRef.current = next;
    setPending(next);
    writeStoredArray(PENDING_STORAGE_KEY, next);
  }, []);

  const sync = useCallback(async () => {
    if (syncingRef.current) {
      resyncRequestedRef.current = true;
      return;
    }
    syncingRef.current = true;
    setSyncState("syncing");
    try {
      for (const operation of [...pendingRef.current]) {
        try {
          if (operation.action === "add") {
            await api.add(operation.code, operation.name);
          } else {
            await api.remove(operation.code);
          }
        } catch (error) {
          setSyncState(error instanceof ApiError && error.status === 401 ? "local" : "pending");
          return;
        }
        commitPending(pendingRef.current.filter((item) => item !== operation));
      }

      const server = await api.read();
      const merged = new Map(entriesRef.current.map((entry) => [entry.code, entry]));
      for (const item of server.items) {
        if (!merged.has(item.code)) {
          merged.set(item.code, {
            code: item.code,
            exchange: inferExchange(item.code),
            name: item.name,
            addedAt: item.added_at,
          });
        }
      }
      commitEntries([...merged.values()].sort((left, right) => right.addedAt.localeCompare(left.addedAt)));
      setSyncState("synced");
    } catch (error) {
      setSyncState(error instanceof ApiError && error.status === 401 ? "local" : "pending");
    } finally {
      syncingRef.current = false;
      if (resyncRequestedRef.current) {
        resyncRequestedRef.current = false;
        queueMicrotask(() => void sync());
      }
    }
  }, [api, commitEntries, commitPending]);

  const enqueue = useCallback((operation: PendingOperation) => {
    commitPending([
      ...pendingRef.current.filter((item) => item.code !== operation.code),
      operation,
    ]);
    void sync();
  }, [commitPending, sync]);

  const remove = useCallback((code: string) => {
    const current = entriesRef.current.find((entry) => entry.code === code);
    if (!current) return;
    commitEntries(entriesRef.current.filter((entry) => entry.code !== code));
    enqueue({ action: "remove", code, name: current.name });
  }, [commitEntries, enqueue]);

  const toggle = useCallback((stock: WatchableStock, source: WatchlistSource) => {
    if (entriesRef.current.some((entry) => entry.code === stock.code)) {
      remove(stock.code);
      return;
    }
    const entry: WatchlistEntry = {
      code: stock.code,
      exchange: stock.exchange,
      name: stock.name,
      addedAt: new Date().toISOString(),
      snapshot: {
        source,
        score: stock.score,
        confidence: stock.confidence,
        riskGate: stock.risk_gate,
        sector: stock.sector,
        fundFlow: stock.dimension_scores.fund_flow ?? null,
        price: stock.quote.price,
        pct: stock.quote.pct,
        marketCap: stock.quote.market_cap ?? null,
      },
    };
    commitEntries([entry, ...entriesRef.current]);
    enqueue({ action: "add", code: entry.code, name: entry.name });
  }, [commitEntries, enqueue, remove]);

  useEffect(() => {
    void sync();
    const handleOnline = () => void sync();
    window.addEventListener("online", handleOnline);
    return () => window.removeEventListener("online", handleOnline);
  }, [sync]);

  const value = useMemo<WatchlistContextValue>(() => ({
    entries,
    syncState,
    pendingCount: pending.length,
    isWatched: (code) => entries.some((entry) => entry.code === code),
    toggle,
    remove,
    sync,
  }), [entries, pending.length, remove, sync, syncState, toggle]);

  return <WatchlistContext.Provider value={value}>{children}</WatchlistContext.Provider>;
}

export function useWatchlist() {
  return useContext(WatchlistContext);
}
