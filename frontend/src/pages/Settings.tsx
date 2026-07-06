import i18n from "@/i18n";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Database, KeyRound, Loader2, MessageSquareMore, Play, RefreshCw, RotateCcw, Save, Server, ShieldCheck, SlidersHorizontal, Square, UserCircle2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { api, isAuthRequiredError, type ChannelRuntimeStatus, type DataSourceSettings, type LLMProviderOption, type LLMSettings } from "@/lib/api";
import { getApiAuthKey, setApiAuthKey } from "@/lib/apiAuth";
import {
  clearBrowserModelSettings,
  defaultBrowserModelSettings,
  loadBrowserModelSettings,
  saveBrowserModelSettings,
  type BrowserModelSettings,
} from "@/lib/browserModelSettings";

interface LLMFormState {
  provider: string;
  model_name: string;
  base_url: string;
  temperature: number;
  timeout_seconds: number;
  max_retries: number;
  reasoning_effort: string;
}

type SettingsView = "user" | "advanced" | "admin";

const fieldClass =
  "w-full rounded-md border bg-background px-3 py-2 text-sm outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20 disabled:cursor-not-allowed disabled:opacity-60";
const labelClass = "text-sm font-medium";
const hintClass = "text-xs text-muted-foreground";

function toForm(settings: LLMSettings): LLMFormState {
  return {
    provider: settings.provider,
    model_name: settings.model_name,
    base_url: settings.base_url,
    temperature: settings.temperature,
    timeout_seconds: settings.timeout_seconds,
    max_retries: settings.max_retries,
    reasoning_effort: settings.reasoning_effort || "",
  };
}

export function Settings() {
  const { t } = useTranslation();
  const [settings, setSettings] = useState<LLMSettings | null>(null);
  const [dataSettings, setDataSettings] = useState<DataSourceSettings | null>(null);
  const [channelStatus, setChannelStatus] = useState<ChannelRuntimeStatus | null>(null);
  const [form, setForm] = useState<LLMFormState | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [localApiKey, setLocalApiKeyState] = useState(() => getApiAuthKey());
  const [browserModel, setBrowserModel] = useState<BrowserModelSettings>(() => loadBrowserModelSettings());
  const [clearApiKey, setClearApiKey] = useState(false);
  const [tushareToken, setTushareToken] = useState("");
  const [clearTushareToken, setClearTushareToken] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [browserModelSaving, setBrowserModelSaving] = useState(false);
  const [dataSaving, setDataSaving] = useState(false);
  const [channelRefreshing, setChannelRefreshing] = useState(false);
  const [channelAction, setChannelAction] = useState<"start" | "stop" | null>(null);
  const [settingsLoadError, setSettingsLoadError] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<SettingsView>("user");

  useEffect(() => {
    let alive = true;

    Promise.allSettled([
      api.getLLMSettings(),
      api.getDataSourceSettings(),
      api.getChannelStatus(),
    ])
      .then(([llmResult, dataSourceResult, channelResult]) => {
        if (!alive) return;

        if (llmResult.status === "fulfilled") {
          setSettings(llmResult.value);
          setForm(toForm(llmResult.value));
          const nextProviders = llmResult.value.providers || [];
          const savedBrowserModel = loadBrowserModelSettings();
          const provider =
            nextProviders.find((item) => item.name === savedBrowserModel.provider)
            || nextProviders.find((item) => item.name === llmResult.value.provider)
            || nextProviders[0];
          if (provider) {
            setBrowserModel({
              ...defaultBrowserModelSettings(provider),
              ...loadBrowserModelSettings(provider),
              provider: provider.name,
            });
          } else {
            setBrowserModel(savedBrowserModel);
          }
        } else {
          const message = llmResult.reason instanceof Error ? llmResult.reason.message : "未知错误";
          setSettingsLoadError(message);
          if (isAuthRequiredError(llmResult.reason)) {
            toast.error(message);
          } else {
            toast.error(`加载 LLM 设置失败：${message}`);
          }
        }

        if (dataSourceResult.status === "fulfilled") {
          setDataSettings(dataSourceResult.value);
        } else {
          const message = dataSourceResult.reason instanceof Error ? dataSourceResult.reason.message : "未知错误";
          setSettingsLoadError(message);
          if (isAuthRequiredError(dataSourceResult.reason)) {
            toast.error(message);
          } else {
            toast.error(`加载数据源设置失败：${message}`);
          }
        }

        if (channelResult.status === "fulfilled") {
          setChannelStatus(channelResult.value);
        } else {
          const message = channelResult.reason instanceof Error ? channelResult.reason.message : "未知错误";
          toast.error(`${t("settings.channels.refreshFailed")}: ${message}`);
          setChannelStatus(null);
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
    };
  }, [t]);

  const refreshChannelStatus = async () => {
    setChannelRefreshing(true);
    try {
      setChannelStatus(await api.getChannelStatus());
    } catch (error) {
      toast.error(`${t("settings.channels.refreshFailed")}：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setChannelRefreshing(false);
    }
  };

  const setChannelsRunning = async (action: "start" | "stop") => {
    setChannelAction(action);
    try {
      const updated = action === "start" ? await api.startChannels() : await api.stopChannels();
      setChannelStatus(updated);
      toast.success(action === "start" ? t("settings.channels.started") : t("settings.channels.stoppedToast"));
    } catch (error) {
      toast.error(`${action === "start" ? t("settings.channels.startFailed") : t("settings.channels.stopFailed")}：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setChannelAction(null);
    }
  };

  const providers = settings?.providers ?? [];
  const selectedProvider = useMemo<LLMProviderOption | undefined>(
    () => providers.find((provider) => provider.name === form?.provider),
    [form?.provider, providers],
  );
  const selectedBrowserProvider = useMemo<LLMProviderOption | undefined>(
    () => providers.find((provider) => provider.name === browserModel.provider),
    [browserModel.provider, providers],
  );

  const applyProviderDefaults = (provider = selectedProvider) => {
    if (!provider || !form) return;
    setForm({
      ...form,
      model_name: provider.default_model,
      base_url: provider.default_base_url,
    });
  };

  const onProviderChange = (name: string) => {
    const provider = providers.find((item) => item.name === name);
    if (!provider || !form) return;
    setForm({
      ...form,
      provider: provider.name,
      model_name: provider.default_model,
      base_url: provider.default_base_url,
    });
    setApiKey("");
    setClearApiKey(false);
  };

  const applyBrowserProviderDefaults = (provider = selectedBrowserProvider) => {
    if (!provider) return;
    setBrowserModel((current) => ({
      ...current,
      model_name: provider.default_model,
      base_url: provider.default_base_url,
    }));
  };

  const onBrowserProviderChange = (name: string) => {
    const provider = providers.find((item) => item.name === name);
    if (!provider) return;
    setBrowserModel((current) => ({
      ...defaultBrowserModelSettings(provider),
      enabled: current.enabled,
    }));
  };

  const submitLocalApiKey = (event: FormEvent) => {
    event.preventDefault();
    setApiAuthKey(localApiKey);
    toast.success("访问授权已保存到当前浏览器");
    window.location.reload();
  };

  const submitBrowserModelSettings = (event: FormEvent) => {
    event.preventDefault();
    setBrowserModelSaving(true);
    try {
      saveBrowserModelSettings(browserModel);
      toast.success("当前浏览器模型配置已保存");
    } finally {
      setBrowserModelSaving(false);
    }
  };

  const resetBrowserModelSettings = () => {
    clearBrowserModelSettings();
    setBrowserModel(defaultBrowserModelSettings(selectedBrowserProvider || providers[0]));
    toast.success("当前浏览器模型配置已清除");
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;
    setSaving(true);
    try {
      const updated = await api.updateLLMSettings({
        ...form,
        api_key: apiKey.trim() || undefined,
        clear_api_key: clearApiKey,
      });
      setSettings(updated);
      setForm(toForm(updated));
      setApiKey("");
      setClearApiKey(false);
      toast.success("LLM 设置已保存");
    } catch (error) {
      toast.error(`保存 LLM 设置失败：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setSaving(false);
    }
  };

  const submitDataSources = async (event: FormEvent) => {
    event.preventDefault();
    setDataSaving(true);
    try {
      const updated = await api.updateDataSourceSettings({
        tushare_token: tushareToken.trim() || undefined,
        clear_tushare_token: clearTushareToken,
      });
      setDataSettings(updated);
      setTushareToken("");
      setClearTushareToken(false);
      toast.success("数据源设置已保存");
    } catch (error) {
      toast.error(`保存数据源设置失败：${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setDataSaving(false);
    }
  };

  const hasLocalAuth = Boolean(localApiKey.trim());

  const localApiAccessSection = (
    <form onSubmit={submitLocalApiKey} className="rounded-lg border bg-card p-5 shadow-sm">
      <div className="mb-4 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <KeyRound className="h-4 w-4 text-primary" />
          <h2 className="text-base font-semibold">{"访问授权"}</h2>
          <span className="rounded-md bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">普通用户必填</span>
          <span className={hasLocalAuth ? "rounded-md bg-success/10 px-2 py-0.5 text-xs font-medium text-success" : "rounded-md bg-warning/10 px-2 py-0.5 text-xs font-medium text-warning"}>
            {hasLocalAuth ? "已保存在本浏览器" : "未设置"}
          </span>
        </div>
        <p className="text-sm text-muted-foreground">{"远程访问时，在这个浏览器里保存一次管理员提供的授权码，或服务器 API Key。它只解决“你能不能用这个系统”的问题。"}</p>
      </div>
      <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
        <label className="grid gap-2">
          <span className={labelClass}>{"授权码 / 服务器 API Key"}</span>
          <input
            type="password"
            value={localApiKey}
            onChange={(event) => setLocalApiKeyState(event.target.value)}
            className={fieldClass}
            placeholder={"请输入管理员提供的授权码，或服务器 API Key"}
            autoComplete="current-password"
          />
        </label>
        <button
          type="submit"
          className="inline-flex items-center justify-center gap-2 self-end rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90"
        >
          <Save className="h-4 w-4" />
          {i18n.t("settings.save")}
        </button>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">{"只保存在当前浏览器；不会上传保存到服务器。留空后保存可清除。"}</p>
    </form>
  );

  if (loading || !form || !settings || !dataSettings) {
    return (
      <div className="mx-auto max-w-5xl space-y-6 p-6">
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">{"设置"}</h1>
          <p className="max-w-3xl text-sm text-muted-foreground">{"配置服务器访问、模型凭证和市场数据源 Token。"}</p>
        </div>
        {localApiAccessSection}
        <div className="flex min-h-32 items-center justify-center rounded-lg border bg-card p-5 text-sm text-muted-foreground">
          {settingsLoadError ? (
            <div className="text-center">
              <div className="font-medium text-foreground">{"设置不可用"}</div>
              <div className="mt-1">{settingsLoadError}</div>
            </div>
          ) : (
            <>
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              {"加载中..."}
            </>
          )}
        </div>
      </div>
    );
  }

  const keyStatus = settings.api_key_configured
    ? "已配置"
    : settings.api_key_required
      ? "留空表示保留当前 Key"
      : selectedProvider?.auth_type === "oauth" && selectedProvider.login_command
        ? `该服务商使用 OAuth，请运行：${selectedProvider.login_command}`
        : "该服务商不需要 API Key。";
  const apiKeyDisabled = !selectedProvider?.api_key_required || clearApiKey;
  const tushareStatus = dataSettings.tushare_token_configured
    ? "已配置"
    : "留空表示保留当前 Token";
  const channelRows = channelStatus
    ? Object.entries(channelStatus.channels ?? {}).sort(([a], [b]) => a.localeCompare(b))
    : [];
  const channelEnabledCount = channelRows.filter(([, item]) => item.enabled).length;
  const channelLoadedCount = channelRows.filter(([, item]) => item.loaded).length;
  const channelUnavailableCount = channelRows.filter(([, item]) => item.available === false).length;
  const channelBusy = channelRefreshing || channelAction !== null;
  const browserModelKeyHint = selectedBrowserProvider?.api_key_required
    ? "可填写你的模型 API Key，或管理员提供的授权码；只保存在当前浏览器。"
    : selectedBrowserProvider?.auth_type === "oauth" && selectedBrowserProvider.login_command
      ? `该服务商使用登录授权，请在服务器环境运行：${selectedBrowserProvider.login_command}`
      : "该服务商不需要 API Key。";
  const browserModelApiKeyDisabled = !selectedBrowserProvider?.api_key_required;
  const hasBrowserModelKey = Boolean(browserModel.api_key?.trim());

  const roleTabs: Array<{ id: SettingsView; title: string; desc: string }> = [
    { id: "user", title: "普通使用者", desc: "只配置能不能访问、用谁的模型" },
    { id: "advanced", title: "高级设置", desc: "使用自己的模型 API 或接口地址" },
    { id: "admin", title: "管理员设置", desc: "影响服务器默认能力和数据源" },
  ];

  const userModelChoiceSection = (
    <section className="rounded-lg border bg-card p-5 shadow-sm">
      <div className="mb-5 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <UserCircle2 className="h-4 w-4 text-primary" />
          <h2 className="text-base font-semibold">{"模型使用方式"}</h2>
          <span className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">可用默认值</span>
        </div>
        <p className="text-sm text-muted-foreground">
          {"普通用户可以直接使用管理员配置好的服务器模型；只有想用自己额度时，才需要填写个人 API Key。"}
        </p>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-md border bg-muted/20 p-4">
          <div className="flex items-center justify-between gap-3">
            <div className="font-medium">{"使用服务器默认模型"}</div>
            <span className={!hasBrowserModelKey ? "rounded-md bg-success/10 px-2 py-1 text-xs font-medium text-success" : "rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground"}>
              {!hasBrowserModelKey ? "当前使用" : "备用"}
            </span>
          </div>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            {"适合第一次使用。管理员已经在服务器上配置模型时，你不需要再填写模型、Base URL 或温度参数。"}
          </p>
        </div>

        <div className="rounded-md border bg-muted/20 p-4">
          <div className="flex items-center justify-between gap-3">
            <div className="font-medium">{"使用我的模型 API"}</div>
            <span className={hasBrowserModelKey ? "rounded-md bg-success/10 px-2 py-1 text-xs font-medium text-success" : "rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground"}>
              {hasBrowserModelKey ? "已配置" : "可选"}
            </span>
          </div>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            {"适合多人访问时各自使用自己的额度。这个 Key 只保存在当前浏览器，不会写入服务器。"}
          </p>
          <button
            type="button"
            onClick={() => setActiveView("advanced")}
            className="mt-3 inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm font-medium transition hover:bg-muted"
          >
            <SlidersHorizontal className="h-4 w-4" />
            打开高级设置
          </button>
        </div>
      </div>
    </section>
  );

  const browserModelSection = (
    <form onSubmit={submitBrowserModelSettings} className="rounded-lg border bg-card p-5 shadow-sm">
      <div className="mb-5 flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-primary" />
            <h2 className="text-base font-semibold">{"我的模型 API（高级）"}</h2>
          </div>
          <p className="max-w-3xl text-sm text-muted-foreground">
            {"可选。填写后，Agent、Swarm 和 AI Berkshire 会优先使用本浏览器配置；留空时继续使用服务器默认模型。"}
          </p>
        </div>
        <button
          type="button"
          onClick={resetBrowserModelSettings}
          className="inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground"
        >
          <RotateCcw className="h-4 w-4" />
          {"清除本地配置"}
        </button>
      </div>

      <label className="mb-5 flex items-start gap-3 rounded-md border bg-muted/20 p-4">
        <input
          type="checkbox"
          checked={browserModel.enabled}
          onChange={(event) => setBrowserModel((current) => ({ ...current, enabled: event.target.checked }))}
          className="mt-1 h-4 w-4 rounded border"
        />
        <span>
          <span className="block text-sm font-medium">启用我的模型配置</span>
          <span className="mt-1 block text-xs text-muted-foreground">
            关闭时，新任务使用服务器默认模型；开启后，当前浏览器发起的 Agent、Swarm 和 AI Berkshire 任务才会使用下面的配置。
          </span>
        </span>
      </label>

      <div className="grid gap-4 lg:grid-cols-2">
        <label className="grid gap-2">
          <span className={labelClass}>{"模型服务商"}</span>
          <select
            value={browserModel.provider}
            onChange={(event) => onBrowserProviderChange(event.target.value)}
            className={fieldClass}
          >
            {providers.map((provider) => (
              <option key={provider.name} value={provider.name}>{provider.label}</option>
            ))}
          </select>
          <span className={hintClass}>{"这里影响当前浏览器发起的任务，不会改服务器全局配置。"}</span>
        </label>

        <label className="grid gap-2">
          <span className={labelClass}>{"模型"}</span>
          <div className="flex gap-2">
            <input
              value={browserModel.model_name}
              onChange={(event) => setBrowserModel((current) => ({ ...current, model_name: event.target.value }))}
              className={fieldClass}
              placeholder={selectedBrowserProvider?.default_model}
              required
            />
            <button
              type="button"
              onClick={() => applyBrowserProviderDefaults()}
              className="inline-flex shrink-0 items-center gap-2 rounded-md border px-3 py-2 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground"
              title="使用服务商默认值"
            >
              <RotateCcw className="h-4 w-4" />
              <span className="hidden sm:inline">{"默认"}</span>
            </button>
          </div>
        </label>

        <label className="grid gap-2">
          <span className={labelClass}>{"Base URL"}</span>
          <input
            value={browserModel.base_url || ""}
            onChange={(event) => setBrowserModel((current) => ({ ...current, base_url: event.target.value }))}
            className={fieldClass}
            placeholder={selectedBrowserProvider?.default_base_url}
            disabled={selectedBrowserProvider?.auth_type === "oauth"}
          />
        </label>

        <label className="grid gap-2">
          <span className={labelClass}>{selectedBrowserProvider?.auth_type === "oauth" ? "登录授权" : "模型 API Key / 授权码"}</span>
          <div className="relative">
            <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <input
              type="password"
              value={browserModel.api_key || ""}
              onChange={(event) => setBrowserModel((current) => ({ ...current, api_key: event.target.value }))}
              className={`${fieldClass} pl-9`}
              placeholder={browserModelApiKeyDisabled ? "该服务商不需要 API Key" : "请输入模型 API Key，或管理员提供的授权码"}
              disabled={browserModelApiKeyDisabled}
              autoComplete="current-password"
            />
          </div>
          <span className={hintClass}>{browserModelKeyHint}</span>
        </label>
      </div>

      <details className="mt-4 rounded-md border bg-muted/20 p-4">
        <summary className="cursor-pointer text-sm font-medium">{"高级生成参数（一般不用改）"}</summary>
        <div className="mt-4 grid gap-4 md:grid-cols-4">
          <label className="grid gap-2">
            <span className={labelClass}>{"温度"}</span>
            <input
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={browserModel.temperature}
              onChange={(event) => setBrowserModel((current) => ({ ...current, temperature: Number(event.target.value) }))}
              className={fieldClass}
            />
          </label>
          <label className="grid gap-2">
            <span className={labelClass}>{"超时秒数"}</span>
            <input
              type="number"
              min={1}
              max={3600}
              step={1}
              value={browserModel.timeout_seconds}
              onChange={(event) => setBrowserModel((current) => ({ ...current, timeout_seconds: Number(event.target.value) }))}
              className={fieldClass}
            />
          </label>
          <label className="grid gap-2">
            <span className={labelClass}>{"重试次数"}</span>
            <input
              type="number"
              min={0}
              max={20}
              step={1}
              value={browserModel.max_retries}
              onChange={(event) => setBrowserModel((current) => ({ ...current, max_retries: Number(event.target.value) }))}
              className={fieldClass}
            />
          </label>
          <label className="grid gap-2">
            <span className={labelClass}>{"推理强度"}</span>
            <select
              value={browserModel.reasoning_effort || ""}
              onChange={(event) => setBrowserModel((current) => ({ ...current, reasoning_effort: event.target.value }))}
              className={fieldClass}
            >
              <option value="">{"关闭"}</option>
              <option value="low">{"低"}</option>
              <option value="medium">{"中"}</option>
              <option value="high">{"高"}</option>
              <option value="max">{"最高"}</option>
            </select>
          </label>
        </div>
      </details>

      <div className="mt-5 flex flex-wrap items-center gap-3">
        <button
          type="submit"
          disabled={browserModelSaving}
          className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-70"
        >
          {browserModelSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          {browserModelSaving ? "保存中" : "保存到当前浏览器"}
        </button>
        <span className="text-xs text-muted-foreground">{"不会写入服务器全局配置；更适合多人访问时各自使用自己的额度。"}</span>
      </div>
    </form>
  );

  const channelsSection = (
    <section className="rounded-lg border bg-card p-5 shadow-sm">
      <div className="mb-5 flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <MessageSquareMore className="h-4 w-4 text-primary" />
            <h2 className="text-base font-semibold">{t("settings.channels.title")}</h2>
          </div>
          <p className="max-w-3xl text-sm text-muted-foreground">{t("settings.channels.description")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={refreshChannelStatus}
            disabled={channelBusy}
            className="inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
          >
            {channelRefreshing ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            {t("settings.channels.refresh")}
          </button>
          <button
            type="button"
            onClick={() => setChannelsRunning("start")}
            disabled={channelBusy || !channelStatus}
            className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {channelAction === "start" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            {t("settings.channels.start")}
          </button>
          <button
            type="button"
            onClick={() => setChannelsRunning("stop")}
            disabled={channelBusy || !channelStatus}
            className="inline-flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
          >
            {channelAction === "stop" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Square className="h-4 w-4" />}
            {t("settings.channels.stop")}
          </button>
        </div>
      </div>

      {channelStatus ? (
        <>
          <div className="mb-4 grid gap-3 md:grid-cols-4">
            <div className="rounded-md border bg-muted/20 px-3 py-2">
              <div className="text-xs text-muted-foreground">{t("settings.channels.runtime")}</div>
              <div className="text-sm font-medium">{channelStatus.running ? t("settings.channels.running") : t("settings.channels.stopped")}</div>
            </div>
            <div className="rounded-md border bg-muted/20 px-3 py-2">
              <div className="text-xs text-muted-foreground">{t("settings.channels.enabled")}</div>
              <div className="text-sm font-medium">{channelEnabledCount}</div>
            </div>
            <div className="rounded-md border bg-muted/20 px-3 py-2">
              <div className="text-xs text-muted-foreground">{t("settings.channels.loaded")}</div>
              <div className="text-sm font-medium">{channelLoadedCount}</div>
            </div>
            <div className="rounded-md border bg-muted/20 px-3 py-2">
              <div className="text-xs text-muted-foreground">{t("settings.channels.unavailable")}</div>
              <div className="text-sm font-medium">{channelUnavailableCount}</div>
            </div>
          </div>

          <div className="overflow-hidden rounded-md border">
            <table className="w-full text-sm">
              <thead className="bg-muted/40 text-xs text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">{t("settings.channels.channel")}</th>
                  <th className="px-3 py-2 text-left font-medium">{t("settings.channels.state")}</th>
                  <th className="px-3 py-2 text-left font-medium">{t("settings.channels.recovery")}</th>
                </tr>
              </thead>
              <tbody>
                {channelRows.map(([name, item]) => (
                  <tr key={name} className="border-t">
                    <td className="px-3 py-2 align-top">
                      <div className="font-medium">{item.display_name || name}</div>
                      <div className="text-xs text-muted-foreground">{name}</div>
                    </td>
                    <td className="px-3 py-2 align-top">
                      <div className="flex flex-wrap gap-1.5">
                        <span className={`rounded-full px-2 py-0.5 text-xs ${item.enabled ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground"}`}>
                          {item.enabled ? t("settings.channels.enabled") : t("settings.channels.disabled")}
                        </span>
                        <span className={`rounded-full px-2 py-0.5 text-xs ${item.loaded ? "bg-success/10 text-success" : "bg-muted text-muted-foreground"}`}>
                          {item.loaded ? t("settings.channels.loaded") : t("settings.channels.notLoaded")}
                        </span>
                        <span className={`rounded-full px-2 py-0.5 text-xs ${item.running ? "bg-success/10 text-success" : "bg-muted text-muted-foreground"}`}>
                          {item.running ? t("settings.channels.running") : t("settings.channels.stopped")}
                        </span>
                      </div>
                    </td>
                    <td className="max-w-md px-3 py-2 align-top text-xs text-muted-foreground">
                      {item.install_hint || item.error || t("settings.channels.noRecovery")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <div className="rounded-md border bg-muted/20 px-4 py-6 text-center text-sm text-muted-foreground">
          {t("settings.channels.refreshFailed")}
        </div>
      )}
    </section>
  );

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{"设置"}</h1>
        <p className="max-w-3xl text-sm text-muted-foreground">
          {"先选择你的身份。普通用户只需要完成访问授权；高级和管理员配置默认收起，避免误改影响多人使用。"}
        </p>
      </div>

      <section className="grid gap-3 md:grid-cols-3">
        {roleTabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveView(tab.id)}
            className={`rounded-md border bg-card p-4 text-left transition hover:border-primary/50 hover:bg-muted/20 ${
              activeView === tab.id ? "border-primary bg-primary/5" : ""
            }`}
          >
            <div className="flex items-center justify-between gap-3">
              <span className="font-medium">{tab.title}</span>
              {activeView === tab.id ? <ShieldCheck className="h-4 w-4 text-primary" /> : null}
            </div>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">{tab.desc}</p>
          </button>
        ))}
      </section>

      {activeView === "user" ? (
        <>
          {localApiAccessSection}
          {userModelChoiceSection}
          <section className="rounded-lg border bg-card p-5 shadow-sm">
            <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <h2 className="text-base font-semibold">{"下一步"}</h2>
                <p className="mt-1 text-sm text-muted-foreground">
                  {"授权可用后，直接回到投研报告向导开始生成报告。只有遇到模型额度或连接问题时，再进入高级设置。"}
                </p>
              </div>
              <a
                href="/berkshire"
                className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90"
              >
                去生成投研报告
              </a>
            </div>
          </section>
        </>
      ) : null}

      {activeView === "advanced" ? (
        <>
          {browserModelSection}
        </>
      ) : null}

      {activeView === "admin" ? (
        <>
          {channelsSection}

          <div className="space-y-2">
        <h2 className="text-lg font-semibold tracking-tight">{"服务器全局 LLM 设置（管理员）"}</h2>
        <p className="max-w-3xl text-sm text-muted-foreground">{"只建议管理员使用；会写入服务器 agent/.env，影响所有没有本地模型配置的用户。"}</p>
      </div>

      <form onSubmit={submit} className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(320px,0.8fr)]">
        <section className="rounded-lg border bg-card p-5 shadow-sm">
          <div className="mb-5 flex items-center gap-2">
            <Server className="h-4 w-4 text-primary" />
            <h2 className="text-base font-semibold">{"连接"}</h2>
          </div>

          <div className="grid gap-4">
            <label className="grid gap-2">
              <span className={labelClass}>{i18n.t("settings.provider")}</span>
              <select
                value={form.provider}
                onChange={(event) => onProviderChange(event.target.value)}
                className={fieldClass}
              >
                {providers.map((provider) => (
                  <option key={provider.name} value={provider.name}>{provider.label}</option>
                ))}
              </select>
              <span className={hintClass}>{"切换服务商会自动填入推荐模型和接口地址。"}</span>
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>{"模型"}</span>
              <div className="flex gap-2">
                <input
                  value={form.model_name}
                  onChange={(event) => setForm({ ...form, model_name: event.target.value })}
                  className={fieldClass}
                  required
                />
                <button
                  type="button"
                  onClick={() => applyProviderDefaults()}
                  className="inline-flex shrink-0 items-center gap-2 rounded-md border px-3 py-2 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground"
                  title={"使用服务商默认值"}
                >
                  <RotateCcw className="h-4 w-4" />
                  <span className="hidden sm:inline">{"使用默认值"}</span>
                </button>
              </div>
              <span className={hintClass}>{"请填写服务商要求的准确模型 ID。"}</span>
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>{i18n.t("settings.baseUrl")}</span>
              <input
                value={form.base_url}
                onChange={(event) => setForm({ ...form, base_url: event.target.value })}
                className={fieldClass}
                placeholder={selectedProvider?.default_base_url}
                disabled={selectedProvider?.auth_type === "oauth"}
              />
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>
                {selectedProvider?.auth_type === "oauth" ? "OAuth" : "API Key"}
              </span>
              <div className="relative">
                <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <input
                  type="password"
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  className={`${fieldClass} pl-9`}
                  placeholder={keyStatus}
                  autoComplete="current-password"
                  disabled={apiKeyDisabled}
                />
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className={hintClass}>{keyStatus}</span>
                {selectedProvider?.api_key_required ? (
                  <label className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={clearApiKey}
                      onChange={(event) => {
                        setClearApiKey(event.target.checked);
                        if (event.target.checked) setApiKey("");
                      }}
                      className="h-3.5 w-3.5 accent-primary"
                    />
                    {"清除已保存的 API Key"}
                  </label>
                ) : null}
              </div>
            </label>
          </div>
        </section>

        <section className="rounded-lg border bg-card p-5 shadow-sm">
          <div className="mb-5 flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-primary" />
            <h2 className="text-base font-semibold">{"生成设置"}</h2>
          </div>

          <div className="grid gap-4">
            <label className="grid gap-2">
              <span className={labelClass}>{i18n.t("settings.temperature")}</span>
              <input
                type="number"
                min={0}
                max={2}
                step={0.1}
                value={form.temperature}
                onChange={(event) => setForm({ ...form, temperature: Number(event.target.value) })}
                className={fieldClass}
              />
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>{i18n.t("settings.timeoutSeconds")}</span>
              <input
                type="number"
                min={1}
                max={3600}
                step={1}
                value={form.timeout_seconds}
                onChange={(event) => setForm({ ...form, timeout_seconds: Number(event.target.value) })}
                className={fieldClass}
              />
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>{"最大重试次数"}</span>
              <input
                type="number"
                min={0}
                max={20}
                step={1}
                value={form.max_retries}
                onChange={(event) => setForm({ ...form, max_retries: Number(event.target.value) })}
                className={fieldClass}
              />
            </label>

            <label className="grid gap-2">
              <span className={labelClass}>{i18n.t("settings.reasoningEffort")}</span>
              <select
                value={form.reasoning_effort}
                onChange={(event) => setForm({ ...form, reasoning_effort: event.target.value })}
                className={fieldClass}
              >
                <option value="">{"关闭"}</option>
                <option value="low">低</option>
                <option value="medium">中</option>
                <option value="high">高</option>
                <option value="max">最高</option>
              </select>
              <span className={hintClass}>{"模型回答前投入的推理强度；越高越细致，但速度更慢。"}</span>
            </label>

            <div className="rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
              <span className="font-medium text-foreground">{i18n.t("settings.saved")}: </span>
              <span className="break-all font-mono">{settings.env_path}</span>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-70"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              {saving ? i18n.t("settings.saving") : i18n.t("settings.save")}
            </button>
          </div>
        </section>
      </form>

      <form onSubmit={submitDataSources} className="rounded-lg border bg-card p-5 shadow-sm">
        <div className="mb-5 space-y-1">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-primary" />
            <h2 className="text-base font-semibold">{"数据源设置"}</h2>
          </div>
          <p className="text-sm text-muted-foreground">{"配置回测和研究智能体可使用的可选市场数据凭证。"}</p>
        </div>

        <div className="grid gap-5 lg:grid-cols-[minmax(0,1.1fr)_minmax(280px,0.9fr)]">
          <div className="grid gap-4">
            <label className="grid gap-2">
              <span className={labelClass}>{"Tushare Token"}</span>
              <div className="relative">
                <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                <input
                  type="password"
                  value={tushareToken}
                  onChange={(event) => setTushareToken(event.target.value)}
                  className={`${fieldClass} pl-9`}
                  placeholder={tushareStatus}
                  autoComplete="current-password"
                  disabled={clearTushareToken}
                />
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className={hintClass}>{"用于中国 A 股、期货、基金和宏观数据；未设置时会尽量回退到 AKShare。"}</span>
                <label className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                  <input
                    type="checkbox"
                    checked={clearTushareToken}
                    onChange={(event) => {
                      setClearTushareToken(event.target.checked);
                      if (event.target.checked) setTushareToken("");
                    }}
                    className="h-3.5 w-3.5 accent-primary"
                  />
                  {"清除已保存的 Tushare Token"}
                </label>
              </div>
            </label>

            <div className="rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
              <span className="font-medium text-foreground">{i18n.t("settings.saved")}: </span>
              <span className="break-all font-mono">{dataSettings.env_path}</span>
            </div>

            <button
              type="submit"
              disabled={dataSaving}
              className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-70"
            >
              {dataSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              {dataSaving ? i18n.t("settings.saving") : "保存数据源设置"}
            </button>
          </div>

          <div className="rounded-md border bg-muted/20 p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <span className="text-sm font-medium">{"BaoStock"}</span>
              <span className={`rounded-full px-2 py-0.5 text-xs ${dataSettings.baostock_supported ? "bg-success/10 text-success" : "bg-warning/10 text-warning"}`}>
                {dataSettings.baostock_supported ? "加载器可用" : "项目内无加载器"}
              </span>
            </div>
            <div className="space-y-2 text-sm text-muted-foreground">
              <p>{dataSettings.baostock_message}</p>
              <p>
                {dataSettings.baostock_installed
                  ? "Python 包已安装"
                  : "Python 包未安装"}
              </p>
            </div>
          </div>
        </div>
      </form>
        </>
      ) : null}
    </div>
  );
}
