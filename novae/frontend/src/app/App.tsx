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
  X,
  type LucideProps,
} from "lucide-react";

import { MarketOverview, type RadarBoardFilter } from "../pages/MarketOverview";
import type { MarketOverviewLoader } from "../lib/api";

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

const RADAR_FILTER_KEY = "novae:radar-board-filter";

function loadRadarFilter(): RadarBoardFilter | null {
  try {
    const value = window.sessionStorage.getItem(RADAR_FILTER_KEY);
    return value ? (JSON.parse(value) as RadarBoardFilter) : null;
  } catch {
    return null;
  }
}

interface AppProps {
  marketOverviewLoader?: MarketOverviewLoader;
}

export function App({ marketOverviewLoader }: AppProps) {
  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>("overview");
  const [radarFilter, setRadarFilter] = useState<RadarBoardFilter | null>(loadRadarFilter);
  const activeItem = navigation.find((item) => item.id === activeWorkspace) ?? navigation[0];

  const openRadar = (filter: RadarBoardFilter) => {
    setRadarFilter(filter);
    try {
      window.sessionStorage.setItem(RADAR_FILTER_KEY, JSON.stringify(filter));
    } catch {
      // Session persistence is optional; in-memory navigation still works.
    }
    setActiveWorkspace("radar");
  };

  const clearRadarFilter = () => {
    setRadarFilter(null);
    try {
      window.sessionStorage.removeItem(RADAR_FILTER_KEY);
    } catch {
      // Session persistence is optional.
    }
  };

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
        {activeWorkspace === "overview" ? (
          <MarketOverview loadOverview={marketOverviewLoader} onOpenRadar={openRadar} />
        ) : (
          <>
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
                <button
                  className="icon-button"
                  type="button"
                  aria-label="刷新数据"
                  title="刷新数据"
                  disabled
                >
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

              {activeWorkspace === "radar" && radarFilter ? (
                <div className="active-filter" aria-label="当前雷达筛选">
                  <div>
                    <span>当前板块</span>
                    <strong>{radarFilter.name}</strong>
                  </div>
                  <button
                    className="icon-button"
                    type="button"
                    aria-label="清除板块筛选"
                    title="清除板块筛选"
                    onClick={clearRadarFilter}
                  >
                    <X aria-hidden="true" size={17} />
                  </button>
                </div>
              ) : null}

              <section className="empty-workspace" aria-label={`${activeItem.label}数据状态`}>
                <span className="empty-workspace-icon" aria-hidden="true">
                  <activeItem.icon size={24} strokeWidth={1.7} />
                </span>
                <div>
                  <h2>数据准备中</h2>
                  <p>该工作区将在后续阶段接入真实数据。</p>
                </div>
              </section>
            </main>
          </>
        )}
      </div>
    </div>
  );
}
