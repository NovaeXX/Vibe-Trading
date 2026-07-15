import {
  Copy,
  FileText,
  LoaderCircle,
  Search,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import {
  getDailyReportHistory,
  getReportDetail,
  type ReportHistoryResponse,
  type ReportVersion,
} from "../../lib/api";
import { NewsReport } from "./NewsReport";
import { ReportBody } from "./ReportBody";


interface ReportHistoryDialogProps {
  open: boolean;
  onClose: () => void;
  loadHistory?: (query?: string) => Promise<ReportHistoryResponse>;
  loadDetail?: (reportId: string) => Promise<ReportVersion>;
}


function historyLabel(report: ReportVersion): string {
  const formatted = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(report.created_at));
  const analysis = report.metadata.analysis_status === "completed"
    ? "AI 分析"
    : "事实版";
  return `${formatted} · ${analysis}`;
}


export function ReportHistoryDialog({
  open,
  onClose,
  loadHistory = getDailyReportHistory,
  loadDetail = getReportDetail,
}: ReportHistoryDialogProps) {
  const [reports, setReports] = useState<ReportVersion[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ReportVersion | null>(null);
  const [query, setQuery] = useState("");
  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const selectReport = useCallback(async (reportId: string) => {
    setSelectedId(reportId);
    setLoadingDetail(true);
    setError(null);
    try {
      setDetail(await loadDetail(reportId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "报告正文读取失败");
    } finally {
      setLoadingDetail(false);
    }
  }, [loadDetail]);

  const refreshHistory = useCallback(async (search = "") => {
    setLoadingList(true);
    setError(null);
    try {
      const response = await loadHistory(search.trim() || undefined);
      setReports(response.reports);
      if (response.reports.length > 0) {
        const nextId = response.reports.some((item) => item.id === selectedId)
          ? selectedId as string
          : response.reports[0].id;
        await selectReport(nextId);
      } else {
        setSelectedId(null);
        setDetail(null);
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "报告历史读取失败");
    } finally {
      setLoadingList(false);
    }
  }, [loadHistory, selectReport, selectedId]);

  useEffect(() => {
    if (!open) return;
    void refreshHistory();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
    // Reload only when the dialog opens or its loader changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, onClose, loadHistory, loadDetail]);

  if (!open) return null;

  const copyMarkdown = async () => {
    if (!detail?.content_markdown) return;
    try {
      await navigator.clipboard.writeText(detail.content_markdown);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setError("当前浏览器不允许复制，请在正文中手动选择");
    }
  };

  return (
    <div className="report-history-layer">
      <button className="report-history-backdrop" type="button" aria-label="关闭报告历史" onClick={onClose} />
      <section className="report-history-dialog" role="dialog" aria-modal="true" aria-labelledby="report-history-title">
        <header className="report-history-header">
          <div><p>NOVAE</p><h2 id="report-history-title">报告历史</h2></div>
          <div className="report-history-actions">
            <button className="secondary-command" type="button" disabled={!detail?.content_markdown} onClick={() => void copyMarkdown()}>
              <Copy aria-hidden="true" size={15} />{copied ? "已复制" : "复制 Markdown"}
            </button>
            <button className="icon-button" type="button" aria-label="关闭报告历史" title="关闭" onClick={onClose}><X aria-hidden="true" size={18} /></button>
          </div>
        </header>
        <div className="report-history-layout">
          <aside className="report-history-index" aria-label="历史版本索引">
            <form onSubmit={(event) => { event.preventDefault(); void refreshHistory(query); }}>
              <Search aria-hidden="true" size={15} />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索标题、股票或行业" aria-label="搜索报告历史" />
            </form>
            <div className="report-history-list">
              {loadingList && reports.length === 0 ? (
                <div className="report-history-loading"><LoaderCircle aria-hidden="true" size={16} />正在读取历史...</div>
              ) : reports.length === 0 ? (
                <div className="report-history-empty"><FileText aria-hidden="true" size={20} /><span>暂无历史报告</span></div>
              ) : reports.map((report) => (
                <button key={report.id} type="button" data-active={selectedId === report.id} onClick={() => void selectReport(report.id)} aria-label={historyLabel(report)}>
                  <strong>{historyLabel(report)}</strong>
                  <span>原始 {typeof report.metadata.source_news_count === "number" ? report.metadata.source_news_count : "--"} · 有效 {typeof report.metadata.retained_event_count === "number" ? report.metadata.retained_event_count : "--"}</span>
                </button>
              ))}
            </div>
          </aside>
          <div className="report-history-reader">
            {loadingDetail ? (
              <div className="report-reader-state" role="status"><LoaderCircle aria-hidden="true" size={18} />正在读取报告正文...</div>
            ) : detail?.content ? (
              <NewsReport content={detail.content} compact />
            ) : detail?.content_markdown ? (
              <ReportBody markdown={detail.content_markdown} compact />
            ) : (
              <div className="report-reader-state"><FileText aria-hidden="true" size={22} />选择左侧报告查看正文</div>
            )}
            {error ? <div className="report-history-error" role="alert">{error}</div> : null}
          </div>
        </div>
      </section>
    </div>
  );
}
