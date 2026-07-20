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
  type InstrumentId,
  type MarketCode,
  type MarketQuote,
  type RiskGate,
  type ServerWatchlist,
  type ServerWatchlistItem,
} from "../../lib/api";

export const WATCHLIST_STORAGE_KEY = "novae:watchlist:v2";
const LEGACY_WATCHLIST_STORAGE_KEY = "novae:watchlist:v1";
const PENDING_STORAGE_KEY = "novae:watchlist-pending:v2";
const LEGACY_PENDING_STORAGE_KEY = "novae:watchlist-pending:v1";
const RETRY_DELAYS_MS = [500, 1_000] as const;

export type WatchlistSource = "radar" | "potential" | "industry" | "portfolio";
export type WatchlistSyncState = "checking" | "local" | "syncing" | "synced" | "pending";

export interface WatchableStock {
  code: string;
  exchange: string | null;
  market?: MarketCode;
  symbol?: string;
  name: string;
  score: number | null;
  confidence: number | null;
  risk_gate: RiskGate | null;
  sector: string | null;
  dimension_scores: Record<string, number | null>;
  quote: MarketQuote;
}

export interface WatchlistSnapshot {
  source: WatchlistSource;
  score: number | null;
  confidence: number | null;
  riskGate: RiskGate | null;
  sector: string | null;
  fundFlow: number | null;
  price: number | null;
  pct: number | null;
  marketCap: number | null;
}

export interface WatchlistEntry {
  market: MarketCode;
  symbol: string;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  addedAt: string;
  snapshot?: WatchlistSnapshot;
}

interface PendingOperation {
  action: "add" | "remove";
  market: MarketCode;
  symbol: string;
  name: string;
}

export interface WatchlistSyncApi {
  read: () => Promise<ServerWatchlist>;
  add: (item: InstrumentId & { name: string }) => Promise<ServerWatchlistItem>;
  remove: (id: InstrumentId) => Promise<void>;
}

interface WatchlistContextValue {
  entries: WatchlistEntry[];
  syncState: WatchlistSyncState;
  pendingCount: number;
  isWatched: (id: InstrumentId | string) => boolean;
  add: (stock: WatchableStock, source: WatchlistSource) => void;
  toggle: (stock: WatchableStock, source: WatchlistSource) => void;
  remove: (id: InstrumentId | string) => void;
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

function hasStoredValue(key: string): boolean {
  try {
    return window.localStorage.getItem(key) !== null;
  } catch {
    return false;
  }
}

function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

function inferExchange(code: string): "SH" | "SZ" {
  return code.startsWith("6") ? "SH" : "SZ";
}

function legacyExchange(market: MarketCode, symbol: string, exchange: string | null | undefined): "SH" | "SZ" {
  if (market === "A" && (exchange === "SH" || exchange === "SZ")) return exchange;
  return inferExchange(symbol);
}

export function instrumentKey({ market, symbol }: InstrumentId): string {
  return `${market}:${symbol.toUpperCase()}`;
}

function asInstrumentId(id: InstrumentId | string): InstrumentId {
  return typeof id === "string" ? { market: "A", symbol: id } : id;
}

export function instrumentIdFromStock(stock: WatchableStock): InstrumentId {
  return {
    market: stock.market ?? "A",
    symbol: stock.symbol ?? stock.code,
  };
}

function entryFromStored(value: Partial<WatchlistEntry>): WatchlistEntry | null {
  const market = value.market ?? "A";
  const symbol = value.symbol ?? value.code;
  if (
    !["A", "US", "KR", "JP"].includes(market)
    || typeof symbol !== "string"
    || typeof value.code !== "string"
    || typeof value.name !== "string"
    || typeof value.addedAt !== "string"
  ) return null;
  return {
    ...value,
    market: market as MarketCode,
    symbol,
    code: value.code,
    exchange: legacyExchange(market as MarketCode, symbol, value.exchange),
    name: value.name,
    addedAt: value.addedAt,
  };
}

export function readWatchlistV2(): WatchlistEntry[] {
  if (hasStoredValue(WATCHLIST_STORAGE_KEY)) {
    return readStoredArray<Partial<WatchlistEntry>>(WATCHLIST_STORAGE_KEY)
      .map(entryFromStored)
      .filter((entry): entry is WatchlistEntry => entry !== null);
  }
  const legacy = readStoredArray<Partial<WatchlistEntry>>(LEGACY_WATCHLIST_STORAGE_KEY)
    .map(entryFromStored)
    .filter((entry): entry is WatchlistEntry => entry !== null);
  writeStoredArray(WATCHLIST_STORAGE_KEY, legacy);
  return legacy;
}

function pendingFromStored(value: Partial<PendingOperation> & { code?: string }): PendingOperation | null {
  const market = value.market ?? "A";
  const symbol = value.symbol ?? value.code;
  if (
    (value.action !== "add" && value.action !== "remove")
    || !["A", "US", "KR", "JP"].includes(market)
    || typeof symbol !== "string"
    || typeof value.name !== "string"
  ) return null;
  return { action: value.action, market: market as MarketCode, symbol, name: value.name };
}

function readPendingV2(): PendingOperation[] {
  if (hasStoredValue(PENDING_STORAGE_KEY)) {
    return readStoredArray<Partial<PendingOperation>>(PENDING_STORAGE_KEY)
      .map(pendingFromStored)
      .filter((operation): operation is PendingOperation => operation !== null);
  }
  const legacy = readStoredArray<Partial<PendingOperation> & { code?: string }>(LEGACY_PENDING_STORAGE_KEY)
    .map(pendingFromStored)
    .filter((operation): operation is PendingOperation => operation !== null);
  writeStoredArray(PENDING_STORAGE_KEY, legacy);
  return legacy;
}

const emptyContext: WatchlistContextValue = {
  entries: [],
  syncState: "local",
  pendingCount: 0,
  isWatched: () => false,
  add: () => undefined,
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
    readWatchlistV2(),
  );
  const [pending, setPending] = useState<PendingOperation[]>(() =>
    readPendingV2(),
  );
  const [syncState, setSyncState] = useState<WatchlistSyncState>("checking");
  const entriesRef = useRef(entries);
  const entriesVersionRef = useRef(0);
  const pendingRef = useRef(pending);
  const syncingRef = useRef(false);
  const resyncRequestedRef = useRef(false);
  const retryTimerRef = useRef<number | null>(null);
  const retryAttemptsRef = useRef(0);
  const mountedRef = useRef(true);

  const commitEntries = useCallback((next: WatchlistEntry[]) => {
    entriesVersionRef.current += 1;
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
    if (!mountedRef.current) return;
    if (syncingRef.current) {
      resyncRequestedRef.current = true;
      return;
    }
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    syncingRef.current = true;
    setSyncState("syncing");
    const readVersion = entriesVersionRef.current;
    let completed = false;
    let retryable = false;
    try {
      for (const operation of [...pendingRef.current]) {
        try {
          if (operation.action === "add") {
            await api.add({ market: operation.market, symbol: operation.symbol, name: operation.name });
          } else {
            await api.remove({ market: operation.market, symbol: operation.symbol });
          }
        } catch (error) {
          if (!mountedRef.current) return;
          retryable = !isUnauthorized(error);
          setSyncState(isUnauthorized(error) ? "local" : "pending");
          return;
        }
        if (!mountedRef.current) return;
        commitPending(pendingRef.current.filter((item) => item !== operation));
      }

      const server = await api.read();
      if (!mountedRef.current) return;
      if (readVersion === entriesVersionRef.current) {
        const merged = new Map(entriesRef.current.map((entry) => [instrumentKey(entry), entry]));
        for (const item of server.items) {
          const key = instrumentKey(item);
          if (!merged.has(key)) {
            merged.set(key, {
              market: item.market,
              symbol: item.symbol,
              code: item.symbol,
              exchange: legacyExchange(item.market, item.symbol, null),
              name: item.name,
              addedAt: item.added_at,
            });
          }
        }
        commitEntries([...merged.values()].sort((left, right) => right.addedAt.localeCompare(left.addedAt)));
      }
      completed = true;
      setSyncState("synced");
    } catch (error) {
      if (!mountedRef.current) return;
      retryable = !isUnauthorized(error);
      setSyncState(isUnauthorized(error) ? "local" : "pending");
    } finally {
      if (completed) retryAttemptsRef.current = 0;
      syncingRef.current = false;
      if (mountedRef.current && resyncRequestedRef.current) {
        resyncRequestedRef.current = false;
        queueMicrotask(() => {
          if (mountedRef.current) void sync();
        });
      } else if (
        retryable
        && mountedRef.current
        && retryTimerRef.current === null
        && retryAttemptsRef.current < RETRY_DELAYS_MS.length
      ) {
        const delay = RETRY_DELAYS_MS[retryAttemptsRef.current];
        retryAttemptsRef.current += 1;
        retryTimerRef.current = window.setTimeout(() => {
          retryTimerRef.current = null;
          if (mountedRef.current) void sync();
        }, delay);
      } else if (!mountedRef.current) {
        resyncRequestedRef.current = false;
      }
    }
  }, [api, commitEntries, commitPending]);

  const enqueue = useCallback((operation: PendingOperation) => {
    commitPending([
      ...pendingRef.current.filter((item) => instrumentKey(item) !== instrumentKey(operation)),
      operation,
    ]);
    void sync();
  }, [commitPending, sync]);

  const remove = useCallback((id: InstrumentId | string) => {
    const instrument = asInstrumentId(id);
    const key = instrumentKey(instrument);
    const current = entriesRef.current.find((entry) => instrumentKey(entry) === key);
    if (!current) return;
    commitEntries(entriesRef.current.filter((entry) => instrumentKey(entry) !== key));
    enqueue({ action: "remove", market: current.market, symbol: current.symbol, name: current.name });
  }, [commitEntries, enqueue]);

  const add = useCallback((stock: WatchableStock, source: WatchlistSource) => {
    const instrument = instrumentIdFromStock(stock);
    if (entriesRef.current.some((entry) => instrumentKey(entry) === instrumentKey(instrument))) return;
    const entry: WatchlistEntry = {
      market: instrument.market,
      symbol: instrument.symbol,
      code: instrument.symbol,
      exchange: legacyExchange(instrument.market, instrument.symbol, stock.exchange),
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
    enqueue({ action: "add", market: entry.market, symbol: entry.symbol, name: entry.name });
  }, [commitEntries, enqueue]);

  const toggle = useCallback((stock: WatchableStock, source: WatchlistSource) => {
    const instrument = instrumentIdFromStock(stock);
    if (entriesRef.current.some((entry) => instrumentKey(entry) === instrumentKey(instrument))) {
      remove(instrument);
      return;
    }
    add(stock, source);
  }, [add, remove]);

  useEffect(() => {
    mountedRef.current = true;
    void sync();
    const handleOnline = () => void sync();
    window.addEventListener("online", handleOnline);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("online", handleOnline);
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };
  }, [sync]);

  const value = useMemo<WatchlistContextValue>(() => ({
    entries,
    syncState,
    pendingCount: pending.length,
    isWatched: (id) => entries.some((entry) => instrumentKey(entry) === instrumentKey(asInstrumentId(id))),
    add,
    toggle,
    remove,
    sync,
  }), [add, entries, pending.length, remove, sync, syncState, toggle]);

  return <WatchlistContext.Provider value={value}>{children}</WatchlistContext.Provider>;
}

export function useWatchlist() {
  return useContext(WatchlistContext);
}
