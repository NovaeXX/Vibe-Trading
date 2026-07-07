import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { toast } from "sonner";
import {
  AlertTriangle,
  BarChart3,
  BellRing,
  BookOpenCheck,
  BriefcaseBusiness,
  Building2,
  CheckCircle2,
  FileSearch,
  Filter,
  KeyRound,
  Loader2,
  Network,
  Play,
  RefreshCw,
  ShieldCheck,
  Square,
  Target,
  Users,
  type LucideIcon,
} from "lucide-react";
import { SwarmStatusCard } from "@/components/chat/SwarmStatusCard";
import {
  api,
  type BerkshireFeature,
} from "@/lib/api";
import {
  defaultBerkshireVariableValue,
  rememberBerkshireVariableValues,
} from "@/lib/berkshireFormDefaults";
import { loadSavedBrowserModelConfig } from "@/lib/browserModelSettings";
import { buildSwarmStatusFromStarted } from "@/lib/swarmStatus";
import { cn } from "@/lib/utils";
import type { SwarmRunStatus } from "@/types/agent";

const remarkPlugins = [remarkGfm];
const rehypePlugins = [rehypeHighlight];

const FEATURE_ICONS: Record<string, LucideIcon> = {
  "investment-research": FileSearch,
  "investment-team": Users,
  "earnings-review": BookOpenCheck,
  "industry-research": Building2,
  "industry-funnel": Filter,
  "portfolio-review": BriefcaseBusiness,
  "thesis-tracker": Target,
  "news-pulse": BellRing,
};

const FEATURE_ORDER = [
  "investment-research",
  "investment-team",
  "earnings-review",
  "industry-research",
  "industry-funnel",
  "portfolio-review",
  "thesis-tracker",
  "news-pulse",
];

const TASK_GROUPS = [
  {
    title: "研究一家公司",
    desc: "适合判断一家公司是否值得继续跟踪、建仓或复盘。",
    ids: ["investment-research", "earnings-review", "thesis-tracker"],
  },
  {
    title: "研究一个行业",
    desc: "适合梳理行业格局、筛选机会和建立观察清单。",
    ids: ["industry-research", "industry-funnel"],
  },
  {
    title: "管理组合与团队",
    desc: "适合复盘持仓、分工协作和统一投资观点。",
    ids: ["portfolio-review", "investment-team"],
  },
  {
    title: "捕捉新闻机会",
    desc: "适合把新闻事件转成可判断、可追踪的投资线索。",
    ids: ["news-pulse"],
  },
];

const FEATURE_GUIDE: Record<string, { example: string; output: string }> = {
  "investment-research": {
    example: "例如：贵州茅台、腾讯控股、英伟达",
    output: "公司基本面、关键假设、风险点和投资结论。",
  },
  "investment-team": {
    example: "例如：让不同角色分别评估同一家公司",
    output: "多角色观点、分歧点、最终汇总和后续行动。",
  },
  "earnings-review": {
    example: "例如：腾讯 2026Q2 财报、宁德时代年报",
    output: "财报亮点、异常项、经营趋势和后续关注点。",
  },
  "industry-research": {
    example: "例如：半导体、创新药、机器人产业链",
    output: "行业结构、竞争格局、核心变量和重点公司。",
  },
  "industry-funnel": {
    example: "例如：从新能源产业链里筛选候选公司",
    output: "筛选逻辑、候选清单、淘汰原因和下一步验证。",
  },
  "portfolio-review": {
    example: "例如：当前持仓组合、观察名单、调仓计划",
    output: "组合暴露、风险集中度、调仓建议和跟踪事项。",
  },
  "thesis-tracker": {
    example: "例如：跟踪某家公司投资假设是否被验证",
    output: "投资假设、证据变化、偏离信号和处理建议。",
  },
  "news-pulse": {
    example: "例如：政策、财报、突发事件或行业新闻",
    output: "新闻摘要、相关资产、影响路径和跟踪优先级。",
  },
};

const STATUS_LABEL: Record<string, string> = {
  pending: "等待中",
  running: "生成中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  unknown: "未知",
};

const fieldClass =
  "w-full rounded-md border bg-background px-3 py-2 text-sm outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-60";
const labelClass = "text-sm font-medium";
const hintClass = "text-xs text-muted-foreground";

type SwarmRunDetail = Record<string, unknown> & {
  id?: string;
  preset_name?: string;
  status?: string;
  final_report?: string | null;
  agents?: unknown[];
  tasks?: unknown[];
};

function routeFeatureId(pathname: string): string {
  if (pathname === "/berkshire") return "";
  return pathname.replace(/^\/+/, "").split("/")[0] || "";
}

function firstFeatureId(features: BerkshireFeature[]): string {
  return features[0]?.id || "investment-research";
}

function featureIdForPreset(features: BerkshireFeature[], presetName: string | undefined): string {
  if (!presetName) return "";
  return features.find((feature) => feature.preset_name === presetName)?.id || "";
}

function sortFeatures(features: BerkshireFeature[]): BerkshireFeature[] {
  return [...features].sort((a, b) => {
    const ai = FEATURE_ORDER.indexOf(a.id);
    const bi = FEATURE_ORDER.indexOf(b.id);
    return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
  });
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function statusFromRunDetail(detail: SwarmRunDetail | null): SwarmRunStatus | null {
  if (!detail?.id) return null;
  return buildSwarmStatusFromStarted({
    run_id: detail.id,
    preset_name: detail.preset_name,
    status: detail.status,
    agents: Array.isArray(detail.agents) ? detail.agents : [],
    tasks: Array.isArray(detail.tasks) ? detail.tasks : [],
  });
}

function terminalStatus(status: string | undefined): boolean {
  return ["completed", "failed", "cancelled"].includes(status || "");
}

export function Berkshire() {
  const location = useLocation();
  const queryRunId = useMemo(() => new URLSearchParams(location.search).get("run") || "", [location.search]);
  const [features, setFeatures] = useState<BerkshireFeature[]>([]);
  const [selectedId, setSelectedId] = useState(routeFeatureId(location.pathname));
  const [vars, setVars] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [activeRunId, setActiveRunId] = useState("");
  const [runDetail, setRunDetail] = useState<SwarmRunDetail | null>(null);
  const [swarmStatus, setSwarmStatus] = useState<SwarmRunStatus | null>(null);
  const [refreshingRun, setRefreshingRun] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const orderedFeatures = useMemo(() => sortFeatures(features), [features]);
  const selected = useMemo(
    () => orderedFeatures.find((feature) => feature.id === selectedId) || orderedFeatures[0],
    [orderedFeatures, selectedId],
  );
  const status = asString(runDetail?.status, "");
  const finalReport = asString(runDetail?.final_report, "");
  const selectedGuide = selected ? FEATURE_GUIDE[selected.id] : undefined;

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLoadError(null);

    api.listBerkshireFeatures()
      .then((nextFeatures) => {
        if (!alive) return;
        const sorted = sortFeatures(nextFeatures);
        setFeatures(sorted);
        const fromRoute = routeFeatureId(location.pathname);
        setSelectedId((current) => (
          sorted.some((feature) => feature.id === fromRoute)
            ? fromRoute
            : current || firstFeatureId(sorted)
        ));
      })
      .catch((error) => {
        const message = error instanceof Error ? error.message : "加载功能入口失败";
        setLoadError(message);
        toast.error(message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
    };
  }, [location.pathname]);

  useEffect(() => {
    const fromRoute = routeFeatureId(location.pathname);
    if (fromRoute && features.some((feature) => feature.id === fromRoute)) {
      setSelectedId(fromRoute);
    }
  }, [features, location.pathname]);

  useEffect(() => {
    const fromPreset = featureIdForPreset(features, runDetail?.preset_name);
    if (fromPreset) setSelectedId(fromPreset);
  }, [features, runDetail?.preset_name]);

  useEffect(() => {
    if (!selected) return;
    setVars((current) => {
      const next: Record<string, string> = {};
      for (const variable of selected.variables) {
        next[variable.name] = current[variable.name] || defaultBerkshireVariableValue(selected.id, variable.name);
      }
      return next;
    });
  }, [selected?.id]);

  const refreshRun = useCallback(async (runId: string, mode: "manual" | "poll" = "manual") => {
    if (!runId) return;
    if (mode === "manual") setRefreshingRun(true);
    try {
      const detail = await api.getSwarmRun(runId) as SwarmRunDetail;
      setRunDetail(detail);
      setSwarmStatus(statusFromRunDetail(detail));
    } catch (error) {
      if (mode === "manual") {
        toast.error(`刷新任务失败：${error instanceof Error ? error.message : "未知错误"}`);
      }
    } finally {
      if (mode === "manual") setRefreshingRun(false);
    }
  }, []);

  useEffect(() => {
    if (!queryRunId || queryRunId === activeRunId) return;
    setActiveRunId(queryRunId);
    void refreshRun(queryRunId, "poll");
  }, [activeRunId, queryRunId, refreshRun]);

  useEffect(() => {
    if (!activeRunId || terminalStatus(status)) return;
    const timer = window.setInterval(() => {
      void refreshRun(activeRunId, "poll");
    }, 3000);
    return () => window.clearInterval(timer);
  }, [activeRunId, refreshRun, status]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected) return;

    const missing = selected.variables
      .filter((variable) => variable.required && !vars[variable.name]?.trim())
      .map((variable) => variable.label);
    if (missing.length > 0) {
      toast.error(`请填写必填项：${missing.join("、")}`);
      return;
    }
    rememberBerkshireVariableValues(selected.id, vars);
    setSubmitting(true);
    try {
      const llmConfig = loadSavedBrowserModelConfig();
      const response = await api.createBerkshireRun({
        feature_id: selected.id,
        user_vars: vars,
        ...(llmConfig ? { llm_config: llmConfig } : {}),
      });
      setActiveRunId(response.id);
      toast.success("报告任务已提交");
      await refreshRun(response.id, "poll");
    } catch (error) {
      toast.error(`提交失败：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setSubmitting(false);
    }
  };

  const cancelRun = async () => {
    if (!activeRunId) return;
    setCancelling(true);
    try {
      await api.cancelSwarmRun(activeRunId);
      toast.success("取消请求已发送");
      await refreshRun(activeRunId, "poll");
    } catch (error) {
      toast.error(`取消失败：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setCancelling(false);
    }
  };

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
        正在加载 AI Berkshire...
      </div>
    );
  }

  if (loadError && features.length === 0) {
    return (
      <div className="mx-auto max-w-4xl p-8">
        <div className="rounded-md border border-amber-500/30 bg-amber-500/5 p-5">
          <div className="flex items-center gap-2 font-medium text-amber-700 dark:text-amber-300">
            <AlertTriangle className="h-5 w-5" />
            无法加载 AI Berkshire
          </div>
          <p className="mt-2 text-sm text-muted-foreground">{loadError}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen p-6 lg:p-8">
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
        <header className="flex flex-col gap-4 border-b pb-6 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs font-medium text-muted-foreground">
              <Network className="h-3.5 w-3.5" />
              中文投研工作台
            </div>
            <h1 className="mt-3 text-3xl font-bold tracking-tight">投研报告向导</h1>
            <p className="mt-2 max-w-3xl text-sm text-muted-foreground">
              按“选择任务、填写目标、生成报告、阅读输出”四步完成。新用户不需要理解所有工作流，先从当前最接近的研究目标开始。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1 rounded-md border px-2 py-1">
              <ShieldCheck className="h-3.5 w-3.5" />
              Key 或授权码仅保存在本浏览器
            </span>
            <span className="inline-flex items-center gap-1 rounded-md border px-2 py-1">
              <BarChart3 className="h-3.5 w-3.5" />
              8 个工作流
            </span>
          </div>
        </header>

        <section className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_420px]">
          <div className="space-y-6">
            <section>
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold">第 1 步：选择你要完成的任务</h2>
                  <p className="mt-1 text-sm text-muted-foreground">按用户目标分组，保留原有 8 个投研工作流。</p>
                </div>
                <span className="text-xs text-muted-foreground">{orderedFeatures.length} 个工作流</span>
              </div>
              <div className="space-y-5">
                {TASK_GROUPS.map((group) => {
                  const groupFeatures = group.ids
                    .map((id) => orderedFeatures.find((feature) => feature.id === id))
                    .filter((feature): feature is BerkshireFeature => Boolean(feature));
                  if (groupFeatures.length === 0) return null;

                  return (
                    <div key={group.title} className="space-y-3">
                      <div>
                        <h3 className="text-sm font-semibold">{group.title}</h3>
                        <p className="mt-1 text-xs text-muted-foreground">{group.desc}</p>
                      </div>
                      <div className="grid gap-3 md:grid-cols-2">
                        {groupFeatures.map((feature) => {
                          const Icon = FEATURE_ICONS[feature.id] || FileSearch;
                          const active = selected?.id === feature.id;
                          return (
                            <button
                              key={feature.id}
                              type="button"
                              onClick={() => setSelectedId(feature.id)}
                              className={cn(
                                "rounded-md border bg-card p-4 text-left transition hover:border-primary/50 hover:bg-muted/30",
                                active && "border-primary bg-primary/5",
                              )}
                            >
                              <div className="flex items-start gap-3">
                                <div className={cn(
                                  "flex h-9 w-9 shrink-0 items-center justify-center rounded-md border",
                                  active ? "border-primary/30 bg-primary/10 text-primary" : "bg-background text-muted-foreground",
                                )}>
                                  <Icon className="h-4 w-4" />
                                </div>
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <h4 className="font-semibold">{feature.title}</h4>
                                    {active ? <CheckCircle2 className="h-4 w-4 text-primary" /> : null}
                                  </div>
                                  <p className="mt-1 text-sm leading-6 text-muted-foreground">{feature.description}</p>
                                </div>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            <section className="grid gap-3 md:grid-cols-4">
              {["选择任务", "填写目标", "生成报告", "阅读输出"].map((step, index) => (
                <div key={step} className="rounded-md border bg-card px-3 py-2">
                  <div className="text-xs text-muted-foreground">第 {index + 1} 步</div>
                  <div className="mt-1 text-sm font-medium">{step}</div>
                </div>
              ))}
            </section>

            <form onSubmit={submit} className="space-y-6">
              <section className="rounded-md border p-5">
                <div className="mb-5 flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <Target className="h-4 w-4 text-primary" />
                      <h2 className="text-lg font-semibold">第 2 步：填写 {selected?.title || "投研任务"}</h2>
                    </div>
                    {selectedGuide ? (
                      <p className="mt-2 text-sm text-muted-foreground">{selectedGuide.example}</p>
                    ) : null}
                  </div>
                  <span className="rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground">
                    {selected?.variables.filter((variable) => variable.required).length || 0} 个必填项
                  </span>
                </div>
                <div className="grid gap-4 md:grid-cols-2">
                  {selected?.variables.map((variable) => (
                    <label key={variable.name} className="grid gap-2">
                      <span className={labelClass}>
                        {variable.label}
                        {variable.required ? <span className="ml-1 text-danger">*</span> : null}
                      </span>
                      <input
                        value={vars[variable.name] || ""}
                        onChange={(event) => setVars((current) => ({ ...current, [variable.name]: event.target.value }))}
                        className={fieldClass}
                        placeholder={variable.description}
                      />
                      <span className={hintClass}>{variable.description}</span>
                    </label>
                  ))}
                </div>
              </section>

              <section className="rounded-md border p-5">
                <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <KeyRound className="h-4 w-4 text-primary" />
                      <h2 className="text-lg font-semibold">模型与访问配置</h2>
                    </div>
                    <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
                      默认使用服务器模型；需要使用自己的额度时，再到设置页填写个人 API Key。授权和 Key 都只保存在当前浏览器。
                    </p>
                  </div>
                  <Link
                    to="/settings"
                    className="inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm font-medium transition hover:bg-muted"
                  >
                    <KeyRound className="h-4 w-4" />
                    打开设置
                  </Link>
                </div>
              </section>

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="submit"
                  disabled={submitting || !selected}
                  className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-70"
                >
                  {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  {submitting ? "提交中" : "第 3 步：生成报告"}
                </button>
                <span className="text-xs text-muted-foreground">任务会在后台运行，完成后报告显示在右侧。</span>
              </div>
            </form>
          </div>

          <aside className="space-y-4 xl:sticky xl:top-6 xl:self-start">
            <section className="rounded-md border bg-card p-4">
              <div className="flex items-center gap-2">
                <Target className="h-4 w-4 text-primary" />
                <h2 className="font-semibold">当前任务会产出什么</h2>
              </div>
              <div className="mt-3 space-y-3 text-sm">
                <div>
                  <div className="text-xs text-muted-foreground">已选择</div>
                  <div className="mt-1 font-medium">{selected?.title || "投研任务"}</div>
                </div>
                {selectedGuide ? (
                  <>
                    <div>
                      <div className="text-xs text-muted-foreground">输出内容</div>
                      <div className="mt-1 leading-6">{selectedGuide.output}</div>
                    </div>
                    <div>
                      <div className="text-xs text-muted-foreground">输入示例</div>
                      <div className="mt-1 text-muted-foreground">{selectedGuide.example}</div>
                    </div>
                  </>
                ) : null}
              </div>
            </section>

            <section className="rounded-md border p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="font-semibold">任务状态</h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {activeRunId ? activeRunId : "暂无运行中的任务"}
                  </p>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => activeRunId && refreshRun(activeRunId)}
                    disabled={!activeRunId || refreshingRun}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-md border text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
                    title="刷新"
                  >
                    {refreshingRun ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                  </button>
                  <button
                    type="button"
                    onClick={cancelRun}
                    disabled={!activeRunId || terminalStatus(status) || cancelling}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-md border text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
                    title="取消任务"
                  >
                    {cancelling ? <Loader2 className="h-4 w-4 animate-spin" /> : <Square className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              {runDetail ? (
                <div className="mt-4 grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="rounded-md border px-2 py-2">
                    <div className="text-muted-foreground">状态</div>
                    <div className="mt-1 font-medium">{STATUS_LABEL[status] || status}</div>
                  </div>
                  <div className="rounded-md border px-2 py-2">
                    <div className="text-muted-foreground">Preset</div>
                    <div className="mt-1 truncate font-mono">{asString(runDetail.preset_name, "-")}</div>
                  </div>
                  <div className="rounded-md border px-2 py-2">
                    <div className="text-muted-foreground">报告</div>
                    <div className="mt-1 font-medium">{finalReport ? "已生成" : "等待中"}</div>
                  </div>
                </div>
              ) : (
                <div className="mt-4 rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">
                  提交任务后这里会显示进度。
                </div>
              )}
            </section>

            {swarmStatus ? <SwarmStatusCard status={swarmStatus} /> : null}
          </aside>
        </section>

        <section className="rounded-md border p-5">
          <div className="mb-4 flex items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">第 4 步：阅读报告结果</h2>
            {finalReport ? (
              <span className="rounded-md bg-success/10 px-2 py-1 text-xs font-medium text-success">已完成</span>
            ) : (
              <span className="rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground">等待生成</span>
            )}
          </div>
          {finalReport ? (
            <div className="prose prose-sm max-w-none dark:prose-invert">
              <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins}>{finalReport}</ReactMarkdown>
            </div>
          ) : (
            <div className="rounded-md border border-dashed p-8 text-center text-sm text-muted-foreground">
              任务完成后，Markdown 报告会显示在这里。
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
