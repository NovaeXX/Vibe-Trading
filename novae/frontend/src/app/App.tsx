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

import type { MarketOverviewLoader, PotentialLoader, RadarLoader } from "../lib/api";
import { SettingsDialog } from "../components/settings/SettingsDialog";
import { WatchlistProvider } from "../components/watchlist/WatchlistContext";
import { MarketOverview, type RadarBoardFilter } from "../pages/MarketOverview";
import { MultibaggerPage } from "../pages/Multibagger";
import { RadarPage } from "../pages/Radar";
import { WatchlistPage } from "../pages/Watchlist";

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
  radarLoader?: RadarLoader;
  potentialLoader?: PotentialLoader;
}

function WorkspacePlaceholder({ item, onOpenSettings }: { item: NavigationItem; onOpenSettings: () => void }) {
  const Icon = item.icon;
  return (
    <>
      <header className="topbar">
        <section className="market-status" aria-label="市场状态">
          <div className="market-identity"><span className="market-badge">A股</span><span className="connection-state"><Database aria-hidden="true" size={15} />功能建设中</span></div>
        </section>
        <div className="topbar-actions"><button className="icon-button" type="button" aria-label="刷新数据" title="刷新数据" disabled><RefreshCw aria-hidden="true" size={18} /></button><button className="icon-button" type="button" aria-label="打开设置" title="打开设置" onClick={onOpenSettings}><Settings aria-hidden="true" size={18} /></button></div>
      </header>
      <main className="workspace-content"><header className="page-heading"><p>当前位置</p><h1>{item.label}</h1></header><section className="empty-workspace" aria-label={`${item.label}状态`}><span className="empty-workspace-icon" aria-hidden="true"><Icon size={24} strokeWidth={1.7} /></span><div><h2>功能即将接入</h2><p>当前阶段先完成 A 股核心行情与榜单。</p></div></section></main>
    </>
  );
}

export function App({ marketOverviewLoader, radarLoader, potentialLoader }: AppProps) {
  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>("overview");
  const [radarFilter, setRadarFilter] = useState<RadarBoardFilter | null>(loadRadarFilter);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const activeItem = navigation.find((item) => item.id === activeWorkspace) ?? navigation[0];

  const openRadar = (filter: RadarBoardFilter) => {
    setRadarFilter(filter);
    try { window.sessionStorage.setItem(RADAR_FILTER_KEY, JSON.stringify(filter)); } catch { /* Optional persistence. */ }
    setActiveWorkspace("radar");
  };
  const clearRadarFilter = () => {
    setRadarFilter(null);
    try { window.sessionStorage.removeItem(RADAR_FILTER_KEY); } catch { /* Optional persistence. */ }
  };
  const openRadarWithoutFilter = () => {
    clearRadarFilter();
    setActiveWorkspace("radar");
  };

  return (
    <WatchlistProvider>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand-block"><span className="brand-mark" aria-hidden="true"><ChartNoAxesCombined size={20} strokeWidth={2} /></span><div><h2>NOVAE</h2><p>A股投研观察台</p></div></div>
          <nav className="primary-navigation" aria-label="一级导航">
            {navigation.map((item) => { const Icon = item.icon; const active = item.id === activeWorkspace; return <button className="navigation-item" data-active={active} key={item.id} onClick={() => setActiveWorkspace(item.id)} type="button" aria-current={active ? "page" : undefined}><Icon aria-hidden="true" size={18} strokeWidth={1.8} /><span>{item.label}</span></button>; })}
          </nav>
          <div className="sidebar-foot"><span className="environment-dot" aria-hidden="true" /><span>独立运行环境</span></div>
        </aside>
        <div className="workspace">
          {activeWorkspace === "overview" ? <MarketOverview loadOverview={marketOverviewLoader} onOpenRadar={openRadar} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "radar" ? <RadarPage boardFilter={radarFilter} onClearBoardFilter={clearRadarFilter} loadRanking={radarLoader} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "potential" ? <MultibaggerPage loadRanking={potentialLoader} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "watchlist" ? <WatchlistPage loadRadar={radarLoader} loadPotential={potentialLoader} onOpenRadar={openRadarWithoutFilter} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "daily" ? <WorkspacePlaceholder item={activeItem} onOpenSettings={() => setSettingsOpen(true)} /> : null}
        </div>
      </div>
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </WatchlistProvider>
  );
}
