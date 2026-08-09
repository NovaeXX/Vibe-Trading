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
  ShieldAlert,
  TrendingDown,
  TrendingUp,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";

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

type NewsGroup = "policy_regulatory" | "industry_company" | "commodity_cross";
type NewsGroupFilter = "all" | NewsGroup;

const NEWS_GROUPS: Array<{
  id: NewsGroup;
  label: string;
  icon: LucideIcon;
  categories: NewsCategory[];
}> = [
  { id: "policy_regulatory", label: "政策监管", icon: Landmark, categories: ["policy_macro", "capital_regulatory"] },
  { id: "industry_company", label: "产业公司", icon: Cpu, categories: ["industry_tech", "company"] },
  { id: "commodity_cross", label: "大宗跨市", icon: ChartNoAxesCombined, categories: ["commodity", "index"] },
];

const CATEGORY_CONFIG: Record<NewsCategory, { label: string; icon: LucideIcon }> = {
  policy_macro: { label: "政策与宏观", icon: Landmark },
  industry_tech: { label: "产业与科技", icon: Cpu },
  company: { label: "公司与个股", icon: Building2 },
  capital_regulatory: { label: "资本市场与监管", icon: Landmark },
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

function EventCard({ event, factsOnly }: { event: NewsEventAnalysis; factsOnly: boolean }) {
  const category = CATEGORY_CONFIG[event.category];
  const direction = DIRECTION_CONFIG[event.direction];
  const CategoryIcon = category.icon;
  const DirectionIcon = direction.icon;
  const body = event.content?.trim() || event.summary;
  const showAnalysis = !factsOnly
    && Boolean(event.content?.trim())
    && event.summary.trim() !== body.trim();
  return (
    <article className="news-event-card" data-direction={factsOnly ? undefined : event.direction}>
      <header className="news-event-card-header">
        <span className="news-event-category">
          <CategoryIcon aria-hidden="true" size={15} />
          {category.label}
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
      <p className="news-event-content">{body}</p>
      {showAnalysis ? (
        <div className="news-event-analysis-block">
          <span>影响解读</span>
          <p className="news-event-analysis">{event.summary}</p>
        </div>
      ) : null}
      <div className="news-impact-targets">
        <span>影响对象</span>
        <div>
          {event.targets.map((target) => (
            <span key={`${target.kind}:${target.id}`} className="news-target" data-kind={target.kind} data-direction={event.direction}>
              <small>{TARGET_LABELS[target.kind]}</small>
              <span className="news-target-separator" aria-hidden="true">·</span>
              <span className="news-target-name">{targetText(target)}</span>
              {!factsOnly ? (
                <>
                  <span className="news-target-separator" aria-hidden="true">·</span>
                  <DirectionIcon aria-hidden="true" size={14} />
                  <strong>{direction.label}</strong>
                </>
              ) : null}
            </span>
          ))}
        </div>
      </div>
      {!factsOnly && (event.strength || event.horizon) ? (
        <dl className="news-impact-context">
          {event.strength ? <div><dt>影响强度</dt><dd>{STRENGTH_LABELS[event.strength]}</dd></div> : null}
          {event.horizon ? <div><dt>影响周期</dt><dd>{HORIZON_LABELS[event.horizon]}</dd></div> : null}
          <div><dt>证据事件</dt><dd>{event.evidence_event_ids.length} 条</dd></div>
        </dl>
      ) : null}
      {!factsOnly && event.caveat ? (
        <p className="news-event-caveat"><ShieldAlert aria-hidden="true" size={15} />{event.caveat}</p>
      ) : null}
    </article>
  );
}

export function NewsReport({ content, compact = false }: NewsReportProps) {
  const [activeGroup, setActiveGroup] = useState<NewsGroupFilter>("all");
  const factsOnly = content.status === "facts_only";
  const reportEvents = factsOnly
    ? content.events
    : content.events.filter((event) => event.direction === "bullish" || event.direction === "bearish");
  const visibleGroups = activeGroup === "all"
    ? NEWS_GROUPS
    : NEWS_GROUPS.filter((group) => group.id === activeGroup);

  return (
    <article className="news-report" data-compact={compact || undefined}>
      <header className="news-report-title">
        <div><Newspaper aria-hidden="true" size={17} /><span>NOVAE 新闻情报</span></div>
        <h1>NOVAE A股新闻日报</h1>
        <p>{formatDateTime(content.window_start)} 至 {formatDateTime(content.window_end)} · 北京时间</p>
      </header>

      {(content.important_event_summaries ?? []).length > 0 ? (
        <section className="news-report-highlights" aria-labelledby="news-report-highlights-title">
          <header>
            <h2 id="news-report-highlights-title">重要事件总结</h2>
          </header>
          <ol>
            {(content.important_event_summaries ?? []).map((summary) => (
              <li key={summary}>{summary}</li>
            ))}
          </ol>
        </section>
      ) : null}

      {content.status === "facts_only" ? (
        <div className="news-analysis-fallback" role="status">
          <CircleHelp aria-hidden="true" size={18} />
          <div><strong>事实已收集，方向尚未完成分析</strong><span>新闻与影响对象仍可查看，方向不会以猜测补齐。</span></div>
        </div>
      ) : null}

      {reportEvents.length > 0 ? (
        <nav className="news-group-tabs" role="tablist" aria-label="新闻分类">
          <button type="button" role="tab" aria-selected={activeGroup === "all"} onClick={() => setActiveGroup("all")}>全部</button>
          {NEWS_GROUPS.map((group) => (
            <button key={group.id} type="button" role="tab" aria-selected={activeGroup === group.id} onClick={() => setActiveGroup(group.id)}>{group.label}</button>
          ))}
        </nav>
      ) : null}

      {reportEvents.length === 0 ? (
        <div className="news-report-empty">
          <Newspaper aria-hidden="true" size={24} />
          <span>{factsOnly ? "当前新闻窗口没有可映射到投资对象的事件。" : "当前新闻窗口没有明确看涨或看跌的有效事件。"}</span>
        </div>
      ) : visibleGroups.map((group) => {
        const events = reportEvents.filter((event) => group.categories.includes(event.category));
        if (events.length === 0 && activeGroup === "all") return null;
        const Icon = group.icon;
        return (
          <section key={group.id} className="news-category-section">
            <header>
              <div><Icon aria-hidden="true" size={18} /><h2>{group.label}</h2></div>
              <span>{events.length} 条</span>
            </header>
            {events.length > 0 ? (
              <div className="news-event-grid">
                {events.map((event) => <EventCard key={event.event_id} event={event} factsOnly={factsOnly} />)}
              </div>
            ) : <div className="news-group-empty">当前分类暂无有效新闻事件。</div>}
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
