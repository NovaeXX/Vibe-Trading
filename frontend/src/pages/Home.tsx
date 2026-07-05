import { Link } from "react-router-dom";
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  FileSearch,
  FileText,
  KeyRound,
  Network,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { getApiAuthKey } from "@/lib/apiAuth";
import { loadSavedBrowserModelConfig } from "@/lib/browserModelSettings";

const primaryActions = [
  {
    to: "/berkshire",
    icon: Network,
    title: "生成投研报告",
    desc: "从公司、行业、财报、组合和新闻场景里选择任务，按步骤生成报告。",
    primary: true,
  },
  {
    to: "/agent",
    icon: Bot,
    title: "智能对话",
    desc: "适合临时提问、追问数据、补充观点和继续已有会话。",
  },
  {
    to: "/reports",
    icon: FileText,
    title: "查看报告库",
    desc: "查看历史报告、复盘结论和已生成的研究材料。",
  },
  {
    to: "/settings",
    icon: Settings,
    title: "设置访问与模型",
    desc: "普通用户只需要填写授权码；高级用户可填写自己的模型 Key。",
  },
];

const quickTasks = [
  { to: "/investment-research", label: "研究一家公司", desc: "投资研究" },
  { to: "/earnings-review", label: "复盘一份财报", desc: "财报复盘" },
  { to: "/industry-research", label: "研究一个行业", desc: "行业研究" },
  { to: "/portfolio-review", label: "检查当前组合", desc: "组合复盘" },
  { to: "/news-pulse", label: "捕捉新闻机会", desc: "新闻脉冲" },
];

export function Home() {
  const hasAuth = Boolean(getApiAuthKey()?.trim());
  const browserModel = loadSavedBrowserModelConfig();

  const readiness = [
    {
      icon: ShieldCheck,
      label: "访问授权",
      value: hasAuth ? "已保存在本浏览器" : "未设置",
      tone: hasAuth ? "success" : "warning",
    },
    {
      icon: KeyRound,
      label: "模型来源",
      value: browserModel ? "使用我的浏览器模型" : "使用服务器默认模型",
      tone: browserModel ? "success" : "neutral",
    },
    {
      icon: FileText,
      label: "报告输出",
      value: "生成后在页面内查看",
      tone: "neutral",
    },
  ];

  return (
    <div className="min-h-screen bg-background p-6 lg:p-8">
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
        <header className="flex flex-col gap-4 border-b pb-6 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs font-medium text-muted-foreground">
              <FileSearch className="h-3.5 w-3.5" />
              投研工作台
            </div>
            <h1 className="mt-3 text-3xl font-bold tracking-tight">今天要完成什么投研任务？</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-muted-foreground">
              新用户从“生成投研报告”开始即可；授权和模型配置可以先使用默认值，真正需要时再进入设置页调整。
            </p>
          </div>
          <Link
            to="/berkshire"
            className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition hover:opacity-90"
          >
            开始投研
            <ArrowRight className="h-4 w-4" />
          </Link>
        </header>

        <section className="grid gap-3 md:grid-cols-3">
          {readiness.map(({ icon: Icon, label, value, tone }) => (
            <div key={label} className="rounded-md border bg-card px-4 py-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <Icon className="h-4 w-4 text-primary" />
                  {label}
                </div>
                <span
                  className={
                    tone === "success"
                      ? "rounded-md bg-success/10 px-2 py-1 text-xs font-medium text-success"
                      : tone === "warning"
                        ? "rounded-md bg-warning/10 px-2 py-1 text-xs font-medium text-warning"
                        : "rounded-md bg-muted px-2 py-1 text-xs text-muted-foreground"
                  }
                >
                  {value}
                </span>
              </div>
            </div>
          ))}
        </section>

        <section className="grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(320px,0.8fr)]">
          <div className="grid gap-4 md:grid-cols-2">
            {primaryActions.map(({ to, icon: Icon, title, desc, primary }) => (
              <Link
                key={to}
                to={to}
                className={`rounded-md border bg-card p-5 transition hover:border-primary/50 hover:bg-muted/20 ${
                  primary ? "md:col-span-2 border-primary/30 bg-primary/5" : ""
                }`}
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border bg-background text-primary">
                    <Icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h2 className="font-semibold">{title}</h2>
                      {primary ? <CheckCircle2 className="h-4 w-4 text-primary" /> : null}
                    </div>
                    <p className="mt-1 text-sm leading-6 text-muted-foreground">{desc}</p>
                  </div>
                </div>
              </Link>
            ))}
          </div>

          <aside className="rounded-md border bg-card p-5">
            <div className="mb-4">
              <h2 className="text-base font-semibold">常用投研任务</h2>
              <p className="mt-1 text-sm text-muted-foreground">已经知道目标时，可以直接进入对应流程。</p>
            </div>
            <div className="space-y-2">
              {quickTasks.map((task) => (
                <Link
                  key={task.to}
                  to={task.to}
                  className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm transition hover:border-primary/50 hover:bg-muted/20"
                >
                  <span className="font-medium">{task.label}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{task.desc}</span>
                </Link>
              ))}
            </div>
          </aside>
        </section>
      </div>
    </div>
  );
}
