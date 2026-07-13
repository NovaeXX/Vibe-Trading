import {
  Cat,
  FileText,
  History,
  RefreshCw,
  Settings,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { ReportBody } from "../components/report/ReportBody";
import { ReportHistoryDialog } from "../components/report/ReportHistoryDialog";
import { ReportStatus } from "../components/report/ReportStatus";
import {
  generateDailyReport,
  getDailyReportStatus,
  getLatestDailyReport,
  type DailyReportReadResponse,
  type JobState,
  type ReportVersion,
} from "../lib/api";


interface DailyReportPageProps {
  loadLatest?: () => Promise<DailyReportReadResponse>;
  generateReport?: () => Promise<JobState>;
  loadStatus?: () => Promise<JobState>;
  onOpenSettings?: () => void;
  pollIntervalMs?: number;
}


function metaString(report: ReportVersion | null, key: string): string | null {
  const value = report?.metadata[key];
  return typeof value === "string" ? value : null;
}


function metaNumber(report: ReportVersion | null, key: string): number | null {
  const value = report?.metadata[key];
  return typeof value === "number" ? value : null;
}


function formatDateTime(value: string | null | undefined): string {
  if (!value) return "--";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}


export function DailyReportPage({
  loadLatest = getLatestDailyReport,
  generateReport = generateDailyReport,
  loadStatus = getDailyReportStatus,
  onOpenSettings,
  pollIntervalMs = 1500,
}: DailyReportPageProps) {
  const [report, setReport] = useState<ReportVersion | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);

  const refreshLatest = useCallback(async () => {
    setLoading(true);
    try {
      const response = await loadLatest();
      setReport(response.report);
      setJob(response.refresh_job);
      setError(
        response.refresh_job?.status === "failed"
          ? response.refresh_job.error || "日报生成失败"
          : null,
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "每日日报读取失败");
    } finally {
      setLoading(false);
    }
  }, [loadLatest]);

  useEffect(() => {
    void refreshLatest();
  }, [refreshLatest]);

  useEffect(() => {
    if (job?.status !== "queued" && job?.status !== "running") return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await loadStatus();
        setJob(next);
        if (next.status === "succeeded") {
          await refreshLatest();
        } else if (next.status === "failed") {
          setError(next.error || "日报生成失败");
        }
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "日报状态读取失败");
      }
    }, pollIntervalMs);
    return () => window.clearTimeout(timer);
  }, [job?.status, loadStatus, pollIntervalMs, refreshLatest]);

  const generate = async () => {
    setStarting(true);
    setError(null);
    try {
      setJob(await generateReport());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "日报生成请求失败");
    } finally {
      setStarting(false);
    }
  };

  const phase = metaString(report, "market_phase_label") ?? "阶段未知";
  const newsCount = metaNumber(report, "news_count");
  const importantCount = metaNumber(report, "important_news_count");
  const windowStart = metaString(report, "window_start");
  const windowEnd = metaString(report, "window_end");

  return (
    <>
      <header className="topbar">
        <section className="market-status" aria-label="日报状态">
          <div className="market-identity"><span className="market-badge">A股</span><ReportStatus job={job} hasReport={report !== null} /></div>
        </section>
        <div className="topbar-actions">
          <button className="icon-button" type="button" aria-label="打开报告历史" title="报告历史" onClick={() => setHistoryOpen(true)}><History aria-hidden="true" size={18} /></button>
          <button className="icon-button" type="button" aria-label="刷新日报" title="生成最新日报" disabled={starting || job?.status === "running" || job?.status === "queued"} onClick={() => void generate()}><RefreshCw aria-hidden="true" size={18} /></button>
          <button className="icon-button" type="button" aria-label="打开设置" title="打开设置" onClick={onOpenSettings}><Settings aria-hidden="true" size={18} /></button>
        </div>
      </header>

      <main className="workspace-content daily-report-page">
        <header className="daily-report-heading">
          <div><p>上个交易日收盘至当前</p><h1>每日日报</h1></div>
          <button className="primary-command" type="button" disabled={starting || job?.status === "running" || job?.status === "queued"} onClick={() => void generate()}>
            <RefreshCw aria-hidden="true" size={15} />生成最新日报
          </button>
        </header>

        <section className="report-fact-strip" aria-label="日报数据摘要">
          <div><span>市场阶段</span><strong>{phase}</strong></div>
          <div><span>观察窗口</span><strong>{formatDateTime(windowStart)} - {formatDateTime(windowEnd)}</strong></div>
          <div><span>新闻</span><strong>{newsCount ?? "--"} 条 / 重要 {importantCount ?? "--"}</strong></div>
          <div><span>数据截止</span><strong>{formatDateTime(report?.data_as_of)}</strong></div>
        </section>

        {(job?.status === "running" || job?.status === "queued") && report ? (
          <div className="report-notice" role="status"><Cat aria-hidden="true" size={17} /><span>新日报正在生成，当前继续显示上一版本。</span></div>
        ) : null}
        {error ? (
          <div className="report-notice is-error" role="alert"><TriangleAlert aria-hidden="true" size={17} /><span>{error}</span>{error.includes("403") || error.includes("授权") ? <button type="button" onClick={onOpenSettings}>打开设置</button> : null}</div>
        ) : null}

        <div className="report-reading-area">
          {loading && !report ? (
            <div className="report-loading" role="status"><Cat aria-hidden="true" size={28} /><span>正在读取最近一份事实日报...</span></div>
          ) : report?.content_markdown ? (
            <ReportBody markdown={report.content_markdown} />
          ) : (
            <div className="report-empty-state">
              <FileText aria-hidden="true" size={28} />
              <div><h2>还没有每日日报</h2><p>完成授权后生成，事实版不依赖模型 API。</p></div>
            </div>
          )}
        </div>
      </main>

      <ReportHistoryDialog open={historyOpen} onClose={() => setHistoryOpen(false)} />
    </>
  );
}
