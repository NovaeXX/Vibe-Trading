import type {
  AuctionRankingData,
  AuctionReviewRow,
  AuctionRow,
  AuctionTradeState,
} from "../../lib/auctionApi";

export const AUCTION_ALERT_DISMISSALS_STORAGE_KEY = "novae:auction-buy-alert-dismissals:v1";
const MAX_DISMISSALS = 200;

interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface AuctionBuyAlert {
  key: string;
  signalId: string;
  tradeDate: string;
  code: string;
  exchange: "SH" | "SZ";
  name: string;
  triggerLabel: "集合竞价确认" | "盘中买入";
  priceLabel: "挂单价" | "买入价";
  price: number | null;
  triggeredAt: string;
  stateLabel: string;
}

function tradeStateLabel(state: AuctionTradeState | undefined): string {
  if (state === "open") return "模拟持仓中";
  if (state === "exit_pending") return "等待卖出";
  if (state === "closed") return "已卖出";
  return "买入信号已确认";
}

function toAlert(row: AuctionRow | AuctionReviewRow): AuctionBuyAlert | null {
  if (row.execution_state !== "allow" && !row.trade) return null;
  const auctionTriggered = row.signal.formal_state === "triggered";
  const price = auctionTriggered
    ? row.signal.final_auction?.price ?? row.trade?.entry_price ?? row.quote?.price ?? null
    : row.trade?.entry_price ?? row.quote?.price ?? row.signal.final_auction?.price ?? null;
  const triggeredAt = row.trade?.entry_timestamp
    ?? (auctionTriggered ? row.signal.final_auction?.source_timestamp : row.quote?.timestamp)
    ?? row.quote?.timestamp
    ?? row.signal.created_at;
  return {
    key: `${row.signal.trade_date}:${row.signal.id}`,
    signalId: row.signal.id,
    tradeDate: row.signal.trade_date,
    code: row.signal.code,
    exchange: row.signal.exchange,
    name: row.signal.name,
    triggerLabel: auctionTriggered ? "集合竞价确认" : "盘中买入",
    priceLabel: auctionTriggered ? "挂单价" : "买入价",
    price,
    triggeredAt,
    stateLabel: tradeStateLabel(row.trade?.state),
  };
}

export function collectAuctionBuyAlerts(data: AuctionRankingData): AuctionBuyAlert[] {
  const seen = new Set<string>();
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const reviewRows = Array.isArray(data.review_rows) ? data.review_rows : [];
  return [...rows, ...reviewRows]
    .map(toAlert)
    .filter((alert): alert is AuctionBuyAlert => {
      if (!alert || seen.has(alert.key)) return false;
      seen.add(alert.key);
      return true;
    })
    .sort((left, right) => right.triggeredAt.localeCompare(left.triggeredAt));
}

export function readDismissedAuctionAlerts(storage: StorageLike | null | undefined): string[] {
  if (!storage) return [];
  try {
    const value = JSON.parse(storage.getItem(AUCTION_ALERT_DISMISSALS_STORAGE_KEY) ?? "[]");
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is string => typeof item === "string").slice(-MAX_DISMISSALS);
  } catch {
    return [];
  }
}

export function dismissAuctionAlert(
  storage: StorageLike | null | undefined,
  key: string,
): string[] {
  const next = [...readDismissedAuctionAlerts(storage).filter((item) => item !== key), key]
    .slice(-MAX_DISMISSALS);
  try {
    storage?.setItem(AUCTION_ALERT_DISMISSALS_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Browser privacy settings may block storage; the in-memory close still applies.
  }
  return next;
}
