import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useLocation } from "react-router-dom";
import ReactMarkdown from "react-markdown";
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
  Save,
  ShieldCheck,
  Square,
  Target,
  Users,
  type LucideIcon,
} from "lucide-react";
import { SwarmStatusCard } from "@/components/chat/SwarmStatusCard";
import {
  api,
  isAuthRequiredError,
  type BerkshireFeature,
  type LLMProviderOption,
  type UserLLMRunConfig,
} from "@/lib/api";
import {
  defaultBerkshireLLMSettings,
  loadBerkshireLLMSettings,
  saveBerkshireLLMSettings,
  type BerkshireLLMSettings,
} from "@/lib/berkshireSettings";
import { buildSwarmStatusFromStarted } from "@/lib/swarmStatus";
import { cn } from "@/lib/utils";
import type { SwarmRunStatus } from "@/types/agent";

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

function providerByName(providers: LLMProviderOption[], name: string): LLMProviderOption | undefined {
  return providers.find((provider) => provider.name === name);
}

function normalizeLLMConfig(settings: BerkshireLLMSettings): UserLLMRunConfig {
  return {
    provider: settings.provider.trim(),
    model_name: settings.model_name.trim(),
    base_url: settings.base_url?.trim() || undefined,
    api_key: settings.api_key?.trim() || undefined,
    temperature: Number(settings.temperature) || 0,
    timeout_seconds: Number(settings.timeout_seconds) || 120,
    max_retries: Number(settings.max_retries) || 2,
    reasoning_effort: settings.reasoning_effort?.trim() || undefined,
  };
}

function ownerPasscodeExample(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const value = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value || "";
  return `mfm${value("year")}${value("month")}${value("day")}`;
}

export function Berkshire() {
  const location = useLocation();
  const [features, setFeatures] = useState<BerkshireFeature[]>([]);
  const [providers, setProviders] = useState<LLMProviderOption[]>([]);
  const [selectedId, setSelectedId] = useState(routeFeatureId(location.pathname));
  const [vars, setVars] = useState<Record<string, string>>({});
  const [llm, setLlm] = useState<BerkshireLLMSettings>(() => loadBerkshireLLMSettings());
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
  const selectedProvider = providerByName(providers, llm.provider);
  const status = asString(runDetail?.status, "");
  const finalReport = asString(runDetail?.final_report, "");
  const passcodeExample = useMemo(() => ownerPasscodeExample(), []);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLoadError(null);

    Promise.allSettled([api.listBerkshireFeatures(), api.getLLMSettings()])
      .then(([featuresResult, settingsResult]) => {
        if (!alive) return;

        if (featuresResult.status === "fulfilled") {
          const nextFeatures = sortFeatures(featuresResult.value);
          setFeatures(nextFeatures);
          const fromRoute = routeFeatureId(location.pathname);
          setSelectedId((current) => (
            nextFeatures.some((feature) => feature.id === fromRoute)
              ? fromRoute
              : current || firstFeatureId(nextFeatures)
          ));
        } else {
          const message = featuresResult.reason instanceof Error ? featuresResult.reason.message : "加载功能入口失败";
          setLoadError(message);
          toast.error(message);
        }

        if (settingsResult.status === "fulfilled") {
          const nextProviders = settingsResult.value.providers || [];
          setProviders(nextProviders);
          const saved = loadBerkshireLLMSettings(providerByName(nextProviders, "openai") || nextProviders[0]);
          const provider = providerByName(nextProviders, saved.provider) || providerByName(nextProviders, "openai") || nextProviders[0];
          setLlm(provider ? { ...defaultBerkshireLLMSettings(provider), ...saved, provider: provider.name } : saved);
        } else if (isAuthRequiredError(settingsResult.reason)) {
          const message = settingsResult.reason instanceof Error ? settingsResult.reason.message : "需要 API 认证";
          setLoadError(message);
          toast.error(message);
        }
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
    if (!selected) return;
    setVars((current) => {
      const next: Record<string, string> = {};
      for (const variable of selected.variables) {
        next[variable.name] = current[variable.name] || "";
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
    if (!activeRunId || terminalStatus(status)) return;
    const timer = window.setInterval(() => {
      void refreshRun(activeRunId, "poll");
    }, 3000);
    return () => window.clearInterval(timer);
  }, [activeRunId, refreshRun, status]);

  const changeProvider = (name: string) => {
    const provider = providerByName(providers, name);
    if (!provider) return;
    setLlm({
      ...defaultBerkshireLLMSettings(provider),
      api_key: "",
    });
  };

  const saveModelSettings = () => {
    saveBerkshireLLMSettings(llm);
    toast.success("模型 API 配置已保存到本浏览器");
  };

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
    if (selectedProvider?.api_key_required && !llm.api_key?.trim()) {
      toast.error("请先填写该模型服务商的 API Key");
      return;
    }

    setSubmitting(true);
    try {
      saveBerkshireLLMSettings(llm);
      const response = await api.createBerkshireRun({
        feature_id: selected.id,
        user_vars: vars,
        llm_config: normalizeLLMConfig(llm),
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
            <h1 className="mt-3 text-3xl font-bold tracking-tight">AI Berkshire</h1>
            <p className="mt-2 max-w-3xl text-sm text-muted-foreground">
              选择投研入口，填写研究目标，可使用自己的模型 API Key，或输入授权访问码调用管理员模型额度。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1 rounded-md border px-2 py-1">
              <ShieldCheck className="h-3.5 w-3.5" />
              Key 或访问码仅保存在本浏览器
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
                <h2 className="text-lg font-semibold">选择功能入口</h2>
                <span className="text-xs text-muted-foreground">{orderedFeatures.length} 个入口</span>
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                {orderedFeatures.map((feature) => {
                  const Icon = FEATURE_ICONS[feature.id] || FileSearch;
                  const active = selected?.id === feature.id;
                  return (
                    <button
                      key={feature.id}
                      type="button"
                      onClick={() => setSelectedId(feature.id)}
                      className={cn(
                        "rounded-md border p-4 text-left transition hover:border-primary/50 hover:bg-muted/30",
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
                            <h3 className="font-semibold">{feature.title}</h3>
                            {active ? <CheckCircle2 className="h-4 w-4 text-primary" /> : null}
                          </div>
                          <p className="mt-1 text-sm leading-6 text-muted-foreground">{feature.description}</p>
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>

            <form onSubmit={submit} className="space-y-6">
              <section className="rounded-md border p-5">
                <div className="mb-5 flex items-center gap-2">
                  <Target className="h-4 w-4 text-primary" />
                  <h2 className="text-lg font-semibold">{selected?.title || "投研任务"}</h2>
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
                <div className="mb-5 flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div>
                    <div className="flex items-center gap-2">
                      <KeyRound className="h-4 w-4 text-primary" />
                      <h2 className="text-lg font-semibold">模型 API 配置</h2>
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">
                      这里保存的是你的浏览器本地配置，不会写入服务器全局 `.env`。授权访问码正确时，后端会临时使用管理员配置的模型 Key。
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={saveModelSettings}
                    className="inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm font-medium transition hover:bg-muted"
                  >
                    <Save className="h-4 w-4" />
                    保存配置
                  </button>
                </div>

                <div className="grid gap-4 lg:grid-cols-2">
                  <label className="grid gap-2">
                    <span className={labelClass}>服务商</span>
                    <select value={llm.provider} onChange={(event) => changeProvider(event.target.value)} className={fieldClass}>
                      {providers.map((provider) => (
                        <option key={provider.name} value={provider.name}>{provider.label}</option>
                      ))}
                    </select>
                  </label>

                  <label className="grid gap-2">
                    <span className={labelClass}>模型</span>
                    <input
                      value={llm.model_name}
                      onChange={(event) => setLlm((current) => ({ ...current, model_name: event.target.value }))}
                      className={fieldClass}
                      placeholder={selectedProvider?.default_model}
                    />
                  </label>

                  <label className="grid gap-2">
                    <span className={labelClass}>Base URL</span>
                    <input
                      value={llm.base_url || ""}
                      onChange={(event) => setLlm((current) => ({ ...current, base_url: event.target.value }))}
                      className={fieldClass}
                      placeholder={selectedProvider?.default_base_url}
                    />
                  </label>

                  <label className="grid gap-2">
                    <span className={labelClass}>{selectedProvider?.auth_type === "oauth" ? "OAuth" : "API Key / 授权访问码"}</span>
                    <input
                      type="password"
                      value={llm.api_key || ""}
                      onChange={(event) => setLlm((current) => ({ ...current, api_key: event.target.value }))}
                      className={fieldClass}
                      placeholder={selectedProvider?.api_key_required ? `填写模型 API Key，或 ${passcodeExample}` : "该服务商不需要 API Key"}
                      disabled={!selectedProvider?.api_key_required}
                      autoComplete="current-password"
                    />
                    <span className={hintClass}>
                      {selectedProvider?.api_key_required
                        ? `授权访问码示例：${passcodeExample}。真实模型 Key 或访问码都只保存在本浏览器；正式多人访问前必须配置 HTTPS。`
                        : "该服务商不使用 API Key。"}
                    </span>
                  </label>
                </div>

                <div className="mt-4 grid gap-4 md:grid-cols-4">
                  <label className="grid gap-2">
                    <span className={labelClass}>温度</span>
                    <input
                      type="number"
                      min={0}
                      max={2}
                      step={0.1}
                      value={llm.temperature}
                      onChange={(event) => setLlm((current) => ({ ...current, temperature: Number(event.target.value) }))}
                      className={fieldClass}
                    />
                  </label>
                  <label className="grid gap-2">
                    <span className={labelClass}>超时秒数</span>
                    <input
                      type="number"
                      min={1}
                      max={3600}
                      value={llm.timeout_seconds}
                      onChange={(event) => setLlm((current) => ({ ...current, timeout_seconds: Number(event.target.value) }))}
                      className={fieldClass}
                    />
                  </label>
                  <label className="grid gap-2">
                    <span className={labelClass}>重试次数</span>
                    <input
                      type="number"
                      min={0}
                      max={20}
                      value={llm.max_retries}
                      onChange={(event) => setLlm((current) => ({ ...current, max_retries: Number(event.target.value) }))}
                      className={fieldClass}
                    />
                  </label>
                  <label className="grid gap-2">
                    <span className={labelClass}>推理强度</span>
                    <select
                      value={llm.reasoning_effort || ""}
                      onChange={(event) => setLlm((current) => ({ ...current, reasoning_effort: event.target.value }))}
                      className={fieldClass}
                    >
                      <option value="">关闭</option>
                      <option value="low">低</option>
                      <option value="medium">中</option>
                      <option value="high">高</option>
                      <option value="max">最高</option>
                    </select>
                  </label>
                </div>
              </section>

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="submit"
                  disabled={submitting || !selected}
                  className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-70"
                >
                  {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  {submitting ? "提交中" : "生成报告"}
                </button>
                <span className="text-xs text-muted-foreground">任务会在后台运行，完成后报告显示在右侧。</span>
              </div>
            </form>
          </div>

          <aside className="space-y-4 xl:sticky xl:top-6 xl:self-start">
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
            <h2 className="text-lg font-semibold">报告结果</h2>
            {finalReport ? (
              <span className="rounded-md bg-success/10 px-2 py-1 text-xs font-medium text-success">已完成</span>
            ) : (
              <span className="rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground">等待生成</span>
            )}
          </div>
          {finalReport ? (
            <div className="prose prose-sm max-w-none dark:prose-invert">
              <ReactMarkdown rehypePlugins={rehypePlugins}>{finalReport}</ReactMarkdown>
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
