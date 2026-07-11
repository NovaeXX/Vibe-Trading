import type { MarketQuote, SectionState } from "../../lib/api";

function formatNumber(value: number | null): string {
  if (value === null) return "--";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function formatPct(value: number | null): string {
  if (value === null) return "--";
  const prefix = value > 0 ? "+" : "";
  return `${prefix}${value.toFixed(2)}%`;
}

function movementClass(value: number | null): string {
  if (value === null || value === 0) return "market-flat";
  return value > 0 ? "market-up" : "market-down";
}

interface IndexStripProps {
  quotes: MarketQuote[];
  state: SectionState;
}

export function IndexStrip({ quotes, state }: IndexStripProps) {
  if (state === "unavailable" && quotes.length === 0) {
    return <div className="section-unavailable">指数行情暂不可用</div>;
  }

  return (
    <section className="index-section" aria-labelledby="index-section-title">
      <header className="section-heading compact-heading">
        <div>
          <p>主要指数</p>
          <h2 id="index-section-title">大盘行情</h2>
        </div>
        {state === "stale" && <span className="section-state">缓存数据</span>}
      </header>
      <div className="index-strip">
        {quotes.map((quote) => (
          <article className="index-item" key={`${quote.exchange}-${quote.code}`}>
            <div className="index-name-row">
              <h3>{quote.name}</h3>
              <span>{quote.code}</span>
            </div>
            <div className={`index-value ${movementClass(quote.pct)}`}>
              <strong>{formatNumber(quote.price)}</strong>
              <span>{formatPct(quote.pct)}</span>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
