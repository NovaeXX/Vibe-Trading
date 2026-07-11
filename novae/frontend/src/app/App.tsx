import { useState, type ComponentType } from "react";
import {
  ChartNoAxesCombined,
  Database,
  LayoutDashboard,
  Newspaper,
  Radar,
  RefreshCw,
  Settings,
  Star,
  Telescope,
  type LucideProps,
} from "lucide-react";

type WorkspaceId = "overview" | "radar" | "potential" | "watchlist" | "daily";

type NavigationItem = {
  id: WorkspaceId;
  label: string;
  icon: ComponentType<LucideProps>;
};

const navigation: NavigationItem[] = [
  { id: "overview", label: "市场总览", icon: LayoutDashboard },
  { id: "radar", label: "实时雷达", icon: Radar },
  { id: "potential", label: "高倍潜力", icon: Telescope },
  { id: "watchlist", label: "自选股", icon: Star },
  { id: "daily", label: "每日日报", icon: Newspaper },
];

export function App() {
  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>("overview");
  const activeItem = navigation.find((item) => item.id === activeWorkspace) ?? navigation[0];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-block">
          <span className="brand-mark" aria-hidden="true">
            <ChartNoAxesCombined size={20} strokeWidth={2} />
          </span>
          <div>
            <h2>NOVAE</h2>
            <p>A股投研观察台</p>
          </div>
        </div>

        <nav className="primary-navigation" aria-label="一级导航">
          {navigation.map((item) => {
            const Icon = item.icon;
            const isActive = item.id === activeWorkspace;

            return (
              <button
                className="navigation-item"
                data-active={isActive}
                key={item.id}
                onClick={() => setActiveWorkspace(item.id)}
                type="button"
                aria-current={isActive ? "page" : undefined}
              >
                <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="sidebar-foot">
          <span className="environment-dot" aria-hidden="true" />
          <span>独立运行环境</span>
        </div>
      </aside>

      <div className="workspace">
        <header className="topbar">
          <section className="market-status" aria-label="市场状态">
            <div className="market-identity">
              <span className="market-badge">A股</span>
              <span className="connection-state">
                <Database aria-hidden="true" size={15} />
                数据待连接
              </span>
            </div>
            <dl className="status-metadata">
              <div>
                <dt>市场阶段</dt>
                <dd>待判断</dd>
              </div>
              <div>
                <dt>数据时间</dt>
                <dd>--</dd>
              </div>
            </dl>
          </section>

          <div className="topbar-actions">
            <button className="icon-button" type="button" aria-label="刷新数据" title="刷新数据" disabled>
              <RefreshCw aria-hidden="true" size={18} />
            </button>
            <button className="icon-button" type="button" aria-label="打开设置" title="打开设置">
              <Settings aria-hidden="true" size={18} />
            </button>
          </div>
        </header>

        <main className="workspace-content">
          <header className="page-heading">
            <p>当前位置</p>
            <h1>{activeItem.label}</h1>
          </header>

          <section className="empty-workspace" aria-label={`${activeItem.label}数据状态`}>
            <span className="empty-workspace-icon" aria-hidden="true">
              <activeItem.icon size={24} strokeWidth={1.7} />
            </span>
            <div>
              <h2>数据服务尚未启动</h2>
              <p>连接建立后将在此显示最新的 A股市场数据。</p>
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
