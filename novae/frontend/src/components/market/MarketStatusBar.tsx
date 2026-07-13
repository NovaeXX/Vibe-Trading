import { Database, RefreshCw, Settings, TriangleAlert } from "lucide-react";

import type { DataMeta, DataMode } from "../../lib/api";

const phaseLabels = {
  pre_market: "盘前",
  intraday: "盘中",
  lunch_break: "午间休市",
  after_close: "已收盘",
  holiday: "休市",
} as const;

const modeLabels = {
  live: "盘中实时",
  previous_close: "最近收盘",
  official_close: "当日收盘",
} as const;

function formatTime(value: string | undefined): string {
  if (!value) return "--";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "--";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed);
}

interface MarketStatusBarProps {
  meta: DataMeta | null;
  dataMode: DataMode | null;
  refreshing: boolean;
  onRefresh: () => void;
  onOpenSettings?: () => void;
}

export function MarketStatusBar({
  meta,
  dataMode,
  refreshing,
  onRefresh,
  onOpenSettings,
}: MarketStatusBarProps) {
  const isStale = meta?.cache_state === "stale" || meta?.cache_state === "unavailable";

  return (
    <header className="topbar market-topbar">
      <section className="market-status" aria-label="市场状态">
        <div className="market-identity">
          <span className="market-badge">A股</span>
          <span className={`connection-state${isStale ? " is-stale" : ""}`}>
            {isStale ? (
              <TriangleAlert aria-hidden="true" size={15} />
            ) : (
              <Database aria-hidden="true" size={15} />
            )}
            {meta ? modeLabels[dataMode ?? "previous_close"] : "正在连接"}
          </span>
        </div>
        <dl className="status-metadata">
          <div>
            <dt>市场阶段</dt>
            <dd>{meta ? phaseLabels[meta.market_phase] : "正在判断"}</dd>
          </div>
          <div>
            <dt>交易日</dt>
            <dd>{meta?.trade_date ?? "--"}</dd>
          </div>
          <div>
            <dt>数据时间</dt>
            <dd>{formatTime(meta?.as_of)}</dd>
          </div>
        </dl>
      </section>

      <div className="topbar-actions">
        <button
          className="icon-button"
          type="button"
          aria-label="刷新数据"
          title="刷新数据"
          onClick={onRefresh}
          disabled={refreshing}
        >
          <RefreshCw
            aria-hidden="true"
            className={refreshing ? "is-spinning" : undefined}
            size={18}
          />
        </button>
        <button className="icon-button" type="button" aria-label="打开设置" title="打开设置" onClick={onOpenSettings}>
          <Settings aria-hidden="true" size={18} />
        </button>
      </div>
    </header>
  );
}
