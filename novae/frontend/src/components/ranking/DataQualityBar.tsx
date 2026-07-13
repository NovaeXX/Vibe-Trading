import { ChevronDown, Database } from "lucide-react";
import { useState } from "react";

import type { RadarDataQuality } from "../../lib/api";

const dimensionLabels: Record<string, string> = {
  momentum: "价格与成交动量",
  sector_strength: "板块强度",
  fund_flow: "主力资金",
  trend_structure: "趋势结构",
  historical_performance: "历史信号表现",
  catalyst: "新闻与公告催化",
  liquidity: "流动性与可交易性",
};

const sourceLabels: Record<string, string> = {
  tencent: "腾讯财经",
  mootdx: "mootdx 行情",
  cninfo: "巨潮资讯",
  "eastmoney-push2": "东方财富实时数据",
  "eastmoney-datacenter": "东方财富风险数据",
  eastmoney: "东方财富板块数据",
  "sina-moneyflow": "新浪资金流",
  sina: "新浪财经",
  ths: "同花顺热点",
  baidu: "百度股市通",
};

function sourceLabel(source: string) {
  return source
    .split("+")
    .map((item) => sourceLabels[item] ?? item)
    .join(" + ");
}

interface DataQualityBarProps {
  quality?: RadarDataQuality | null;
  warnings?: string[];
}

export function DataQualityBar({ quality, warnings = [] }: DataQualityBarProps) {
  const [open, setOpen] = useState(false);
  if (!quality && warnings.length === 0) return null;

  const dimensions = Object.entries(quality?.dimensions ?? {});
  const completeCount = quality?.complete_dimensions.length ?? 0;
  const issueCount = quality
    ? new Set([...quality.missing_dimensions, ...quality.stale_dimensions]).size
    : warnings.length;

  return (
    <section className="data-quality" data-state={issueCount ? "degraded" : "complete"}>
      <button
        className="data-quality-summary"
        type="button"
        aria-label="查看数据质量详情"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        <Database aria-hidden="true" size={15} />
        <span>{quality ? `数据质量 ${completeCount}/${dimensions.length}` : `数据源提示 ${warnings.length} 项`}</span>
        <small>{issueCount ? `${issueCount} 个维度或来源需注意` : "评分维度完整"}</small>
        <ChevronDown aria-hidden="true" size={15} />
      </button>
      {open ? (
        <div className="data-quality-detail">
          {dimensions.length ? (
            <dl>
              {dimensions.map(([key, item]) => (
                <div key={key} data-state={item.degraded ? "degraded" : "complete"}>
                  <dt>{dimensionLabels[key] ?? key}</dt>
                  <dd>
                    <strong>{item.available_count}/{item.total_count}（{item.coverage_pct.toFixed(1)}%）</strong>
                    <span>{item.reason ?? "覆盖完整"}</span>
                    <small>来源：{sourceLabel(item.source)}</small>
                  </dd>
                </div>
              ))}
            </dl>
          ) : null}
          {warnings.length ? (
            <div className="data-quality-warnings">
              <strong>数据源返回提示</strong>
              <ul>{warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
