import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { AlertTriangle, ArrowLeft, CheckCircle2, FileText, Loader2, RefreshCw, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const remarkPlugins = [remarkGfm];
const rehypePlugins = [rehypeHighlight];

type SwarmTask = {
  status?: string;
};

type SwarmRunDetail = {
  id?: string;
  preset_name?: string;
  status?: string;
  created_at?: string;
  completed_at?: string | null;
  final_report?: string | null;
  tasks?: SwarmTask[];
};

const PRESET_LABELS: Record<string, string> = {
  berkshire_investment_research: "投资研究",
  berkshire_investment_team: "投研团队",
  berkshire_earnings_review: "财报复盘",
  berkshire_industry_research: "行业研究",
  berkshire_industry_funnel: "行业漏斗",
  berkshire_portfolio_review: "组合复盘",
  berkshire_thesis_tracker: "论点追踪",
  berkshire_news_pulse: "新闻脉冲",
};

export function BerkshireReport() {
  const { runId = "" } = useParams();
  const [detail, setDetail] = useState<SwarmRunDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const title = PRESET_LABELS[detail?.preset_name || ""] || "投研报告";
  const finalReport = typeof detail?.final_report === "string" ? detail.final_report : "";
  const taskProgress = useMemo(() => {
    const tasks = Array.isArray(detail?.tasks) ? detail.tasks : [];
    if (tasks.length === 0) return "-";
    const completed = tasks.filter((task) => task.status === "completed").length;
    return `${completed}/${tasks.length}`;
  }, [detail?.tasks]);

  async function load(mode: "initial" | "refresh" = "refresh") {
    if (!runId) return;
    if (mode === "initial") setLoading(true);
    else setRefreshing(true);
    setError(null);
    try {
      const next = await api.getSwarmRun(runId) as SwarmRunDetail;
      setDetail(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载报告失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    void load("initial");
  }, [runId]);

  return (
    <div className="min-h-screen p-6 lg:p-8">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
        <header className="flex flex-col gap-4 border-b pb-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="space-y-3">
            <Link to="/reports" className="inline-flex items-center gap-2 text-sm text-muted-foreground transition hover:text-foreground">
              <ArrowLeft className="h-4 w-4" />
              返回报告库
            </Link>
            <div>
              <div className="inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs font-medium text-muted-foreground">
                <FileText className="h-3.5 w-3.5" />
                投研报告
              </div>
              <h1 className="mt-3 text-3xl font-bold tracking-tight">{title}</h1>
              <p className="mt-2 font-mono text-xs text-muted-foreground">{runId}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void load("refresh")}
            disabled={refreshing || loading}
            className="inline-flex items-center gap-2 rounded-md border px-4 py-2 text-sm font-medium transition hover:bg-muted disabled:opacity-50"
          >
            {refreshing ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            刷新
          </button>
        </header>

        {loading ? (
          <div className="flex min-h-[320px] items-center justify-center text-sm text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            正在加载报告...
          </div>
        ) : null}

        {!loading && error ? (
          <section className="rounded-md border border-amber-500/30 bg-amber-500/5 p-5">
            <div className="flex items-center gap-2 font-medium text-amber-700 dark:text-amber-300">
              <AlertTriangle className="h-5 w-5" />
              报告不可用
            </div>
            <p className="mt-2 text-sm text-muted-foreground">{error}</p>
          </section>
        ) : null}

        {!loading && !error ? (
          <>
            <section className="grid gap-3 md:grid-cols-4">
              <MetaPill label="状态" value={statusLabel(detail?.status)} ok={detail?.status === "completed"} />
              <MetaPill label="任务" value={taskProgress} />
              <MetaPill label="创建时间" value={formatDate(detail?.created_at)} />
              <MetaPill label="完成时间" value={formatDate(detail?.completed_at)} />
            </section>

            <section className="rounded-md border p-5">
              {finalReport ? (
                <div className="prose prose-sm max-w-none overflow-x-auto dark:prose-invert">
                  <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins}>
                    {finalReport}
                  </ReactMarkdown>
                </div>
              ) : (
                <div className="rounded-md border border-dashed p-8 text-center text-sm text-muted-foreground">
                  报告还未生成完成，请稍后刷新。
                </div>
              )}
            </section>
          </>
        ) : null}
      </div>
    </div>
  );
}

function MetaPill({ label, value, ok }: { label: string; value: string; ok?: boolean }) {
  return (
    <div className="rounded-md border px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className={cn("mt-1 flex items-center gap-1.5 text-sm font-medium", ok && "text-success")}>
        {ok === true ? <CheckCircle2 className="h-3.5 w-3.5" /> : ok === false ? <XCircle className="h-3.5 w-3.5" /> : null}
        {value}
      </div>
    </div>
  );
}

function statusLabel(status: string | undefined): string {
  const labels: Record<string, string> = {
    pending: "等待中",
    running: "生成中",
    completed: "已完成",
    failed: "失败",
    cancelled: "已取消",
  };
  return labels[status || ""] || status || "未知";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "-";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}
