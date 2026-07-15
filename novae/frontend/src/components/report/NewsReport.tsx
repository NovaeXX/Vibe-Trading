import {
  Building2,
  ChartNoAxesCombined,
  CircleHelp,
  Clock3,
  Cpu,
  Database,
  Landmark,
  Minus,
  Newspaper,
  Package,
  Scale,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
  type LucideIcon,
} from "lucide-react";

import type {
  DailyNewsReportContent,
  ImpactDirection,
  NewsCategory,
  NewsEventAnalysis,
} from "../../lib/api";


interface NewsReportProps {
  content: DailyNewsReportContent;
  compact?: boolean;
}

const CATEGORY_ORDER: NewsCategory[] = [
  "policy_macro",
  "industry_tech",
  "company",
  "capital_regulatory",
  "commodity",
  "index",
];

const CATEGORY_CONFIG: Record<NewsCategory, { label: string; icon: LucideIcon }> = {
  policy_macro: { label: "政策与宏观", icon: Landmark },
  industry_tech: { label: "产业与科技", icon: Cpu },
  company: { label: "公司与个股", icon: Building2 },
  capital_regulatory: { label: "资本市场与监管", icon: Scale },
  commodity: { label: "大宗商品", icon: Package },
  index: { label: "指数与跨市场", icon: ChartNoAxesCombined },
};

const DIRECTION_CONFIG: Record<ImpactDirection, { label: string; icon: LucideIcon }> = {
  bullish: { label: "看涨", icon: TrendingUp },
  bearish: { label: "看跌", icon: TrendingDown },
  neutral: { label: "中性", icon: Minus },
  unknown: { label: "待判断", icon: CircleHelp },
};

const STRENGTH_LABELS = { low: "低", medium: "中", high: "高" } as const;
const HORIZON_LABELS = {
  intraday: "盘中",
  short: "短期",
  medium: "中期",
  long: "长期",
} as const;
const TARGET_LABELS = {
  stock: "股票",
  industry: "行业",
  commodity: "商品",
  index: "指数",
} as const;

function formatDateTime(value: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

function targetText(target: NewsEventAnalysis["targets"][number]): string {
  return target.kind === "stock"
    ? `${target.name}（${target.id}）`
    : target.name;
}

function EventCard({ event }: { event: NewsEventAnalysis }) {
  const category = CATEGORY_CONFIG[event.category];
  const direction = DIRECTION_CONFIG[event.direction];
  const CategoryIcon = category.icon;
  const DirectionIcon = direction.icon;
  return (
    <article className="news-event-card" data-direction={event.direction}>
      <header className="news-event-card-header">
        <span className="news-event-category">
          <CategoryIcon aria-hidden="true" size={15} />
          {category.label}
        </span>
        <span className="news-impact-direction" data-direction={event.direction}>
          <DirectionIcon aria-hidden="true" size={15} />
          {direction.label}
        </span>
      </header>
      <h3>{event.title}</h3>
      <div className="news-event-source">
        <Clock3 aria-hidden="true" size={14} />
        <time dateTime={event.published_at}>{formatDateTime(event.published_at)}</time>
        <span aria-hidden="true">·</span>
        <Database aria-hidden="true" size={14} />
        <span>{event.source_names.join(" · ")}</span>
      </div>
      <p className="news-event-summary">{event.summary}</p>
      <div className="news-impact-targets">
        <span>影响对象</span>
        <div>
          {event.targets.map((target) => (
            <span key={`${target.kind}:${target.id}`} className="news-target" data-kind={target.kind}>
              <small>{TARGET_LABELS[target.kind]}</small>
              {targetText(target)}
            </span>
          ))}
        </div>
      </div>
      {event.strength || event.horizon ? (
        <dl className="news-impact-context">
          {event.strength ? <div><dt>影响强度</dt><dd>{STRENGTH_LABELS[event.strength]}</dd></div> : null}
          {event.horizon ? <div><dt>影响周期</dt><dd>{HORIZON_LABELS[event.horizon]}</dd></div> : null}
          <div><dt>证据事件</dt><dd>{event.evidence_event_ids.length} 条</dd></div>
        </dl>
      ) : null}
      {event.caveat ? (
        <p className="news-event-caveat"><ShieldAlert aria-hidden="true" size={15} />{event.caveat}</p>
      ) : null}
    </article>
  );
}

export function NewsReport({ content, compact = false }: NewsReportProps) {
  const directionCounts = content.events.reduce<Record<ImpactDirection, number>>(
    (counts, event) => ({ ...counts, [event.direction]: counts[event.direction] + 1 }),
    { bullish: 0, bearish: 0, neutral: 0, unknown: 0 },
  );

  return (
    <article className="news-report" data-compact={compact || undefined}>
      <header className="news-report-title">
        <div><Newspaper aria-hidden="true" size={17} /><span>NOVAE 新闻情报</span></div>
        <h1>NOVAE A股新闻日报</h1>
        <p>{formatDateTime(content.window_start)} 至 {formatDateTime(content.window_end)} · 北京时间</p>
      </header>

      <section className="news-direction-overview" aria-label="新闻影响摘要">
        {(["bullish", "bearish", "neutral", "unknown"] as const).map((value) => {
          const config = DIRECTION_CONFIG[value];
          const Icon = config.icon;
          return (
            <div key={value} data-direction={value}>
              <span><Icon aria-hidden="true" size={16} />{config.label}</span>
              <strong>{directionCounts[value]}</strong>
            </div>
          );
        })}
      </section>

      {content.status === "facts_only" ? (
        <div className="news-analysis-fallback" role="status">
          <CircleHelp aria-hidden="true" size={18} />
          <div><strong>事实已收集，方向尚未完成分析</strong><span>新闻与影响对象仍可查看，方向不会以猜测补齐。</span></div>
        </div>
      ) : null}

      {content.events.length === 0 ? (
        <div className="news-report-empty"><Newspaper aria-hidden="true" size={24} /><span>当前新闻窗口没有可映射到投资对象的事件。</span></div>
      ) : CATEGORY_ORDER.map((category) => {
        const events = content.events.filter((event) => event.category === category);
        if (events.length === 0) return null;
        const config = CATEGORY_CONFIG[category];
        const Icon = config.icon;
        return (
          <section key={category} className="news-category-section">
            <header>
              <div><Icon aria-hidden="true" size={18} /><h2>{config.label}</h2></div>
              <span>{events.length} 条</span>
            </header>
            <div className="news-event-grid">
              {events.map((event) => <EventCard key={event.event_id} event={event} />)}
            </div>
          </section>
        );
      })}

      {content.warnings.length > 0 ? (
        <section className="news-report-warnings" aria-label="数据说明">
          <header><ShieldAlert aria-hidden="true" size={17} /><h2>数据说明</h2></header>
          <ul>{content.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </section>
      ) : null}
      <footer>内容仅用于梳理可追溯新闻事实与受约束的影响判断，不构成投资建议。</footer>
    </article>
  );
}
