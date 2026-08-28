import { CircleAlert, CircleCheck, DatabaseZap } from "lucide-react";

import type { QuantSourceHealth } from "../../lib/api";


function formatTime(value: string | null): string {
  if (!value) return "尚无数据";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(new Date(value));
}


export function SourceHealth({ health }: { health: QuantSourceHealth }) {
  const state = health.fallbackActive
    ? "fallback"
    : health.state === "healthy"
      ? "plugin"
      : health.state === "unavailable" ? "unavailable" : "stale";
  const title = health.fallbackActive
    ? "当前使用备用行情"
    : health.restBackfillRequired
      ? "实时行情正在补洞"
      : health.state === "healthy" ? "同花顺插件已连接" : "同花顺插件不可用";
  const detail = health.fallbackActive
    ? "竞价 / Level2 暂不可用"
    : health.restBackfillRequired
      ? "补洞完成前不模拟成交"
      : health.state === "healthy"
        ? `WS 更新 ${formatTime(health.wsLastEventAt)}`
        : "等待本机同花顺恢复连接";
  const Icon = state === "plugin" ? CircleCheck : state === "fallback" ? DatabaseZap : CircleAlert;
  const level2Text = health.level2State === "available"
    ? `可用 · ${formatTime(health.level2LastBatchAt)}`
    : health.level2State === "stale" ? "已过期" : "不可用";

  return (
    <details className="quant-source-health" data-state={state}>
      <summary role="status" aria-live="polite" aria-label={`${title}，展开查看数据健康`}>
        <Icon aria-hidden="true" size={18} />
        <span><strong>{title}</strong><small>{detail}</small></span>
      </summary>
      <dl>
        <div><dt>插件批次</dt><dd>{formatTime(health.pluginLastBatchAt)}</dd></div>
        <div><dt>Level2</dt><dd>{level2Text}</dd></div>
        <div><dt>丢包</dt><dd>{health.droppedCount}</dd></div>
      </dl>
    </details>
  );
}
