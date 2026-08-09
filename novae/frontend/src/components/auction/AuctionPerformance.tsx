import { Activity, LoaderCircle, ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";

import { InfoPopover } from "../observation/InfoPopover";
import {
  getAuctionPerformance,
  type AuctionPerformanceLoader,
  type AuctionPerformancePayload,
} from "../../lib/api";

function pct(value: number | null): string {
  return value == null ? "--" : `${value.toFixed(2)}%`;
}

export function AuctionPerformance({
  loadPerformance = getAuctionPerformance,
  refreshKey = 0,
}: {
  loadPerformance?: AuctionPerformanceLoader;
  refreshKey?: number;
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
      <section className="auction-performance is-loading" aria-label="策略整体表现">
        <LoaderCircle aria-hidden="true" className="is-spinning" size={16} />
        <span>正在读取策略样本...</span>
      </section>
    );
  }
  if (!value) {
    return (
      <section className="auction-performance is-error" aria-label="策略整体表现">
        <ShieldAlert aria-hidden="true" size={16} />
        <span>{error}</span>
      </section>
    );
  }

  return (
    <section className="auction-performance" aria-label="策略整体表现" data-ready={value.ready}>
      <header>
        <div>
          <Activity aria-hidden="true" size={16} />
          <strong>{value.ready ? "策略整体表现" : "样本积累中"}</strong>
          {error ? <span className="auction-performance-stale">更新失败，显示上次结果</span> : null}
        </div>
        <InfoPopover label="查看策略统计口径">
          <strong>只统计当前策略版本</strong>
          <span>胜率属于整套打板策略，不代表单只股票。不可成交样本不计入执行胜率，但会保留在覆盖率统计中。</span>
          {value.ready ? (
            <dl className="auction-performance-detail-metrics">
              <div><dt>T+3 正收益率</dt><dd>{pct(value.win_rate_3d)}</dd></div>
              <div><dt>T+5 正收益率</dt><dd>{pct(value.win_rate_5d)}</dd></div>
              <div><dt>中位次日收益</dt><dd>{pct(value.median_return_1d)}</dd></div>
              <div><dt>执行覆盖率</dt><dd>{pct(value.execution_coverage_pct)}</dd></div>
              <div><dt>次日连板率</dt><dd>{pct(value.next_day_limit_up_rate)}</dd></div>
              <div><dt>累计最大回撤</dt><dd>{pct(value.maximum_drawdown_pct)}</dd></div>
            </dl>
          ) : null}
        </InfoPopover>
      </header>
      {value.ready ? (
        <div className="auction-performance-content">
          <dl className="auction-performance-metrics">
            <div><dt>策略执行胜率</dt><dd>{pct(value.win_rate_1d)}</dd></div>
            <div><dt>正式信号基准</dt><dd>{pct(value.baseline_win_rate_1d)}</dd></div>
            <div><dt>交易日等权</dt><dd>{pct(value.daily_equal_weight_win_rate)}</dd></div>
            <div><dt>平均次日收益</dt><dd>{pct(value.average_return_1d)}</dd></div>
          </dl>
          <dl className="auction-performance-secondary">
            <div><dt>T+3 正收益率</dt><dd>{pct(value.win_rate_3d)}</dd></div>
            <div><dt>T+5 正收益率</dt><dd>{pct(value.win_rate_5d)}</dd></div>
            <div><dt>执行覆盖率</dt><dd>{pct(value.execution_coverage_pct)}</dd></div>
            <div><dt>累计最大回撤</dt><dd>{pct(value.maximum_drawdown_pct)}</dd></div>
          </dl>
        </div>
      ) : (
        <dl className="auction-performance-progress">
          <div>
            <dt>试算胜率</dt>
            <dd>{pct(value.win_rate_1d)}</dd>
          </div>
          <div>
            <dt>可执行样本</dt>
            <dd>{value.execution_sample_count} / {value.minimum_samples}</dd>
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
    </section>
  );
}
