import {
  Cat,
  FileText,
  History,
  RefreshCw,
  Settings,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { NewsReport } from "../components/report/NewsReport";
import { ReportBody } from "../components/report/ReportBody";
import { ReportHistoryDialog } from "../components/report/ReportHistoryDialog";
import { ReportStatus } from "../components/report/ReportStatus";
import {
  ApiError,
  ensureDailyReport,
  generateDailyReport,
  getDailyReportStatus,
  getLatestDailyReport,
  type AnalysisStatus,
  type DailyReportReadResponse,
  type JobState,
  type ReportVersion,
} from "../lib/api";


interface DailyReportPageProps {
  loadLatest?: () => Promise<DailyReportReadResponse>;
  ensureReport?: () => Promise<DailyReportReadResponse>;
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


function analysisLabel(status: AnalysisStatus | null): string {
  if (status === "completed") return "AI 分析完成";
  if (status === "facts_only") return "事实版";
  return "等待分析";
}


export function DailyReportPage({
  loadLatest = getLatestDailyReport,
  ensureReport = ensureDailyReport,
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

  const applyResponse = useCallback((response: DailyReportReadResponse) => {
    if (response.report !== null) setReport(response.report);
    setJob(response.refresh_job);
    setError(
      response.refresh_job?.status === "failed"
        ? response.refresh_job.error || "日报生成失败"
        : null,
    );
  }, []);

  const refreshLatest = useCallback(async () => {
    try {
      applyResponse(await loadLatest());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "每日日报读取失败");
    }
  }, [applyResponse, loadLatest]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void (async () => {
      try {
        const latest = await loadLatest();
        if (!active) return;
        applyResponse(latest);
      } catch (caught) {
        if (!active) return;
        setError(caught instanceof Error ? caught.message : "每日日报读取失败");
      }
      try {
        const ensured = await ensureReport();
        if (active) applyResponse(ensured);
      } catch (caught) {
        if (active && !(caught instanceof ApiError && caught.status === 401)) {
          setError(caught instanceof Error ? caught.message : "每日日报自动更新失败");
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [applyResponse, ensureReport, loadLatest]);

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

  const content = report?.content ?? null;
  const windowStart = content?.window_start ?? metaString(report, "window_start");
  const windowEnd = content?.window_end ?? metaString(report, "window_end");
  const sourceNewsCount = content?.source_news_count ?? metaNumber(report, "source_news_count");
  const retainedEventCount = content?.retained_event_count ?? metaNumber(report, "retained_event_count");
  const status = content?.status
    ?? (metaString(report, "analysis_status") as AnalysisStatus | null);
  const busy = starting || job?.status === "running" || job?.status === "queued";

  return (
    <>
      <header className="topbar">
        <section className="market-status" aria-label="日报状态">
          <div className="market-identity">
            <span className="market-badge">A股</span>
            <ReportStatus job={job} hasReport={report !== null} analysisStatus={status} />
          </div>
        </section>
        <div className="topbar-actions">
          <button className="icon-button" type="button" aria-label="打开报告历史" title="报告历史" onClick={() => setHistoryOpen(true)}><History aria-hidden="true" size={18} /></button>
          <button className="icon-button" type="button" aria-label="刷新日报" title="生成最新日报" disabled={busy} onClick={() => void generate()}><RefreshCw aria-hidden="true" size={18} /></button>
          <button className="icon-button" type="button" aria-label="打开设置" title="打开设置" onClick={onOpenSettings}><Settings aria-hidden="true" size={18} /></button>
        </div>
      </header>

      <main className="workspace-content daily-report-page">
        <header className="daily-report-heading">
          <div><p>新闻影响分析 · 上个交易日收盘至当前</p><h1>每日日报</h1></div>
          <button className="primary-command" type="button" disabled={busy} onClick={() => void generate()}>
            <RefreshCw aria-hidden="true" size={16} />生成最新日报
          </button>
        </header>

        <section className="report-fact-strip" aria-label="日报数据摘要">
          <div><span>新闻窗口</span><strong>{formatDateTime(windowStart)} - {formatDateTime(windowEnd)}</strong></div>
          <div><span>原始新闻</span><strong>{sourceNewsCount ?? "--"} 条</strong></div>
          <div><span>有效事件</span><strong>{retainedEventCount ?? "--"} 条</strong></div>
          <div><span>分析状态</span><strong>{analysisLabel(status)}</strong></div>
        </section>

        {(job?.status === "running" || job?.status === "queued") && report ? (
          <div className="report-notice" role="status"><Cat aria-hidden="true" size={18} /><span>新日报正在生成，当前继续显示上一版本。</span></div>
        ) : null}
        {error ? (
          <div className="report-notice is-error" role="alert"><TriangleAlert aria-hidden="true" size={18} /><span>{error}</span>{error.includes("401") || error.includes("403") || error.includes("422") || error.includes("授权") ? <button type="button" onClick={onOpenSettings}>打开设置</button> : null}</div>
        ) : null}

        <div className="report-reading-area">
          {loading && !report ? (
            <div className="report-loading" role="status">
              <div className="report-cat-track" aria-hidden="true"><Cat size={26} /></div>
              <span>正在汇总新闻并核验证据...</span>
            </div>
          ) : content ? (
            <NewsReport content={content} />
          ) : report?.content_markdown ? (
            <ReportBody markdown={report.content_markdown} />
          ) : (
            <div className="report-empty-state">
              <FileText aria-hidden="true" size={30} />
              <div><h2>还没有新闻日报</h2><p>完成连接后，进入页面会自动获取当前新闻窗口并生成分析。</p></div>
            </div>
          )}
        </div>
      </main>

      <ReportHistoryDialog open={historyOpen} onClose={() => setHistoryOpen(false)} />
    </>
  );
}
