import { Activity, LoaderCircle, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { InfoPopover } from "../observation/InfoPopover";
import {
  getAuctionPerformance,
  type AuctionPerformanceLoader,
  type AuctionPerformancePayload,
  type AuctionSimulatedTrade,
} from "../../lib/api";

function pct(value: number | null): string {
  return value == null ? "--" : `${value.toFixed(2)}%`;
}

export function AuctionPerformance({
  loadPerformance = getAuctionPerformance,
  refreshKey = 0,
  onOpenHoldings,
}: {
  loadPerformance?: AuctionPerformanceLoader;
  refreshKey?: number;
  onOpenHoldings?: (trades: AuctionSimulatedTrade[]) => void;
}) {
  const [value, setValue] = useState<AuctionPerformancePayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void loadPerformance({ signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setValue(result);
        setError(null);
      })
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof Error ? caught.message : "策略统计暂不可用");
      });
    return () => controller.abort();
  }, [loadPerformance, refreshKey]);

  if (!value && !error) {
    return (
      <section className="auction-performance is-loading" aria-label="胜率分析">
        <LoaderCircle aria-hidden="true" className="is-spinning" size={16} />
        <span>正在读取策略样本...</span>
      </section>
    );
  }
  if (!value) {
    return (
      <section className="auction-performance is-error" aria-label="胜率分析">
        <ShieldAlert aria-hidden="true" size={16} />
        <span>{error}</span>
      </section>
    );
  }

  return (
    <section className="auction-performance" aria-label="胜率分析" data-ready={value.ready}>
      <header>
        <div>
          <Activity aria-hidden="true" size={16} />
          <strong>胜率分析</strong>
          {error ? <span className="auction-performance-stale">更新失败，显示上次结果</span> : null}
        </div>
        <InfoPopover label="查看策略统计口径">
          <strong>历史统计按当前策略版本</strong>
          <span>胜率属于整套打板策略；持仓数量与浮动收益统计全部未平仓，包含旧策略版本仍在管理的持仓。</span>
          <dl className="auction-performance-detail-metrics">
            <div><dt>历史 T+1 正收益率</dt><dd>{pct(value.win_rate_1d)}</dd></div>
            <div><dt>T+3 正收益率</dt><dd>{pct(value.win_rate_3d)}</dd></div>
            <div><dt>T+5 正收益率</dt><dd>{pct(value.win_rate_5d)}</dd></div>
            <div><dt>正式信号基准</dt><dd>{pct(value.baseline_win_rate_1d)}</dd></div>
            <div><dt>执行覆盖率</dt><dd>{pct(value.execution_coverage_pct)}</dd></div>
            <div><dt>历史累计回撤</dt><dd>{pct(value.maximum_drawdown_pct)}</dd></div>
          </dl>
        </InfoPopover>
      </header>
      <div className="auction-performance-content">
        <dl className="auction-performance-metrics">
          <div><dt>模拟交易胜率</dt><dd>{pct(value.trade_win_rate)}</dd></div>
          <div><dt>平均交易收益</dt><dd>{pct(value.average_trade_return)}</dd></div>
          <div><dt>全部持仓浮动收益</dt><dd>{pct(value.average_open_return)}</dd></div>
          <div><dt>已卖出</dt><dd>{value.completed_trade_count}</dd></div>
          <div className="auction-performance-holdings"><dt>持仓中</dt><dd>{onOpenHoldings ? (
            <button
              type="button"
              onClick={() => onOpenHoldings(value.open_trades)}
              disabled={value.open_trade_count === 0}
              aria-label={"查看持仓中的 " + value.open_trade_count + " 只股票"}
              title={value.open_trade_count ? "查看持仓股票" : "当前没有持仓股票"}
            >
              {value.open_trade_count}
            </button>
          ) : value.open_trade_count}</dd></div>
        </dl>
        {value.ready ? (
          <dl className="auction-performance-secondary">
            <div><dt>模拟最大回撤</dt><dd>{pct(value.trade_maximum_drawdown_pct)}</dd></div>
            <div><dt>交易日等权</dt><dd>{pct(value.daily_equal_weight_win_rate)}</dd></div>
            <div><dt>次日连板率</dt><dd>{pct(value.next_day_limit_up_rate)}</dd></div>
            <div><dt>执行覆盖率</dt><dd>{pct(value.execution_coverage_pct)}</dd></div>
          </dl>
        ) : (
        <dl className="auction-performance-progress">
          <div>
            <dt>完成交易</dt>
            <dd>{value.completed_trade_count} / {value.minimum_samples}</dd>
          </div>
          <div>
            <dt>覆盖交易日</dt>
            <dd>{value.covered_trade_days} / {value.minimum_trade_days}</dd>
          </div>
          <div>
            <dt>正式信号</dt>
            <dd>{value.formal_signal_count}</dd>
          </div>
        </dl>
        )}
      </div>
    </section>
  );
}
