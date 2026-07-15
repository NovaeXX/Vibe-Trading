import { Cat, X } from "lucide-react";

import type {
  DataAvailability,
  IndustryIndexDetail,
  IndustryIndexSummary,
  MarketCode,
  MarketQuote,
} from "../../lib/api";
import { formatNumber, formatPct, movementClass } from "../../lib/format";
import { WatchButton } from "../watchlist/WatchButton";
import type { WatchableStock } from "../watchlist/WatchlistContext";
import { InfoPopover } from "./InfoPopover";


const marketLabels: Record<MarketCode, string> = {
  A: "A股",
  US: "美股",
  KR: "韩股",
  JP: "日股",
};

const availabilityLabels: Record<DataAvailability, string> = {
  live: "实时",
  delayed: "延迟",
  stale: "缓存",
  unavailable: "暂不可用",
};

function exchangeFor(market: MarketCode, symbol: string): string | null {
  if (market !== "A") return null;
  return symbol.startsWith("6") ? "SH" : "SZ";
}

function watchableStock(
  detail: IndustryIndexDetail,
  index: number,
): WatchableStock {
  const row = detail.constituents[index];
  const quote: MarketQuote = {
    code: row.instrument.symbol,
    exchange: exchangeFor(row.instrument.market, row.instrument.symbol),
    name: row.name,
    price: row.price,
    pct: row.change_pct,
    volume: null,
    amount: null,
    turnover: null,
    market_cap: null,
    timestamp: row.stamp.as_of,
  };
  return {
    code: row.instrument.symbol,
    exchange: quote.exchange,
    market: row.instrument.market,
    symbol: row.instrument.symbol,
    name: row.name,
    score: null,
    confidence: null,
    risk_gate: null,
    sector: detail.summary.name,
    dimension_scores: {},
    quote,
  };
}

export function IndustryDetailPanel({
  summary,
  detail,
  loading,
  error,
  onClose,
}: {
  summary: IndustryIndexSummary | null;
  detail: IndustryIndexDetail | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
}) {
  if (summary === null) return null;
  const currentSummary = detail?.summary ?? summary;
  const showCoverage = currentSummary.method === "novae_basket"
    && currentSummary.coverage_pct < 100;

  return (
    <div className="industry-detail-layer">
      <div className="industry-detail-backdrop" aria-hidden="true" onClick={onClose} />
      <aside
        className="industry-detail-panel"
        role="dialog"
        aria-modal="true"
        aria-label={`${currentSummary.name} 成分股`}
      >
        <header className="industry-detail-header">
          <div>
            <span>{currentSummary.category}</span>
            <h2>{currentSummary.name}</h2>
          </div>
          <button
            className="icon-button"
            type="button"
            aria-label="关闭产业详情"
            title="关闭产业详情"
            onClick={onClose}
          >
            <X aria-hidden="true" size={18} />
          </button>
        </header>

        <div className="industry-detail-summary" data-has-coverage={showCoverage}>
          <div>
            <span>指数</span>
            <strong>{formatNumber(currentSummary.value)}</strong>
          </div>
          <div>
            <span>涨跌</span>
            <strong className={movementClass(currentSummary.change_pct)}>
              {formatPct(currentSummary.change_pct)}
            </strong>
          </div>
          {showCoverage ? (
            <div className="industry-coverage-summary">
              <span>有效覆盖</span>
              <span className="industry-coverage-value">
                <strong>覆盖 {currentSummary.coverage_pct.toFixed(0)}%</strong>
                <InfoPopover label="查看有效覆盖率说明">
                  <strong>有效覆盖率</strong>
                  <p>表示当前成功取得行情的成分权重占计划总权重的比例，会随数据源可用性变化；低于 60% 时不输出指数值。</p>
                </InfoPopover>
              </span>
            </div>
          ) : null}
        </div>

        {loading ? (
          <div className="industry-detail-loading" role="status">
            <Cat aria-hidden="true" size={24} />
            正在读取成分股
          </div>
        ) : null}
        {error ? <div className="industry-detail-error" role="alert">{error}</div> : null}

        {detail && !loading ? (
          <div className="industry-constituents">
            {detail.constituents.map((row, index) => (
              <article
                className="industry-constituent-row"
                key={`${row.instrument.market}:${row.instrument.symbol}`}
                data-availability={row.stamp.availability}
              >
                <div className="industry-constituent-identity">
                  <span>{marketLabels[row.instrument.market]} · {row.instrument.symbol}</span>
                  <strong>{row.name}</strong>
                </div>
                <div className="industry-constituent-price">
                  <strong>{formatNumber(row.price)}</strong>
                  <span className={movementClass(row.change_pct)}>{formatPct(row.change_pct)}</span>
                </div>
                <div className="industry-constituent-meta">
                  <span>{row.role === "core" ? "核心" : "跟踪"}</span>
                  <span>{row.weight === null ? "--" : `${(row.weight * 100).toFixed(1)}%`}</span>
                  <span data-availability={row.stamp.availability}>
                    {availabilityLabels[row.stamp.availability]}
                  </span>
                </div>
                <WatchButton stock={watchableStock(detail, index)} source="industry" />
              </article>
            ))}
          </div>
        ) : null}
      </aside>
    </div>
  );
}
