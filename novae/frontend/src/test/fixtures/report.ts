import type { DailyNewsReportContent } from "../../lib/api";


export const structuredReport: DailyNewsReportContent = {
  schema_version: "news-report-v1",
  generated_at: "2026-07-15T03:30:00Z",
  window_start: "2026-07-14T15:00:00+08:00",
  window_end: "2026-07-15T11:30:00+08:00",
  source_news_count: 32,
  retained_event_count: 2,
  status: "completed",
  important_event_summaries: [
    "AI 数据中心需求增长，高速光模块出货预期上调。",
    "欧佩克供应安排推动市场重新评估短期原油缺口。",
  ],
  warnings: [],
  events: [
    {
      event_id: "evt-stock",
      title: "中际旭创上调高速光模块出货预期",
      category: "company",
      published_at: "2026-07-15T03:20:00Z",
      source_names: ["NOVAE NEWS"],
      content: "中际旭创表示，AI 数据中心客户需求继续增长，并上调高速光模块出货预期。",
      summary: "AI 数据中心需求增长，对高速光模块订单形成正向支撑。",
      targets: [
        {
          kind: "stock",
          id: "300308",
          name: "中际旭创",
          market: "A",
          relation: "explicit",
        },
      ],
      direction: "bullish",
      strength: "medium",
      horizon: "short",
      evidence_event_ids: ["evt-stock"],
      caveat: "仍需结合正式公告确认。",
    },
    {
      event_id: "evt-oil",
      title: "布伦特原油在减产消息后走高",
      category: "commodity",
      published_at: "2026-07-15T03:10:00Z",
      source_names: ["NOVAE NEWS", "Market Wire"],
      content: "欧佩克公布新的供应安排后，布伦特原油价格走高，市场重新评估短期供应缺口。",
      summary: "供应收缩预期推动原油价格走强。",
      targets: [
        {
          kind: "commodity",
          id: "BRENT",
          name: "布伦特原油",
          market: null,
          relation: "inferred",
        },
        {
          kind: "stock",
          id: "601857",
          name: "中国石油",
          market: "A",
          relation: "inferred",
        },
      ],
      direction: "bearish",
      strength: "low",
      horizon: "intraday",
      evidence_event_ids: ["evt-oil"],
      caveat: null,
    },
  ],
};
