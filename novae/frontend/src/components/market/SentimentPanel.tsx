import type { MarketSentiment, SectionState } from "../../lib/api";

function valueOrDash(value: number | null, suffix = ""): string {
  return value === null ? "--" : `${value}${suffix}`;
}

interface SentimentPanelProps {
  data: MarketSentiment | null;
  state: SectionState;
}

export function SentimentPanel({ data, state }: SentimentPanelProps) {
  return (
    <section className="sentiment-section" aria-labelledby="sentiment-title">
      <header className="section-heading compact-heading">
        <div>
          <p>涨跌停结构</p>
          <h2 id="sentiment-title">市场情绪</h2>
        </div>
        {state === "stale" && <span className="section-state">缓存数据</span>}
      </header>

      {!data && state === "unavailable" ? (
        <div className="section-unavailable">市场情绪暂不可用</div>
      ) : data ? (
        <div className="sentiment-grid">
          <div>
            <span>涨停</span>
            <strong className="market-up">{valueOrDash(data.limit_up_count)}</strong>
          </div>
          <div>
            <span>炸板</span>
            <strong>{valueOrDash(data.broken_limit_count)}</strong>
          </div>
          <div>
            <span>跌停</span>
            <strong className="market-down">{valueOrDash(data.limit_down_count)}</strong>
          </div>
          <div>
            <span>炸板率</span>
            <strong>{valueOrDash(data.break_rate, "%")}</strong>
          </div>
          <div>
            <span>最高连板</span>
            <strong>{valueOrDash(data.max_streak, "板")}</strong>
          </div>
          <div className="ladder-cell">
            <span>连板梯队</span>
            <strong>
              {Object.keys(data.streak_ladder).length
                ? Object.entries(data.streak_ladder)
                    .sort(([left], [right]) => Number(right) - Number(left))
                    .map(([height, count]) => `${height}板 ${count}家`)
                    .join(" · ")
                : "--"}
            </strong>
          </div>
        </div>
      ) : null}
    </section>
  );
}
