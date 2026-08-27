import { useState } from "react";
import {
  ChartNoAxesCombined,
} from "lucide-react";

import type { GlobalObservationLoader, PotentialLoader, QuantDashboardLoader, RadarLoader } from "../lib/api";
import { WorkspaceNavigation } from "../components/navigation/WorkspaceNavigation";
import { SettingsDialog } from "../components/settings/SettingsDialog";
import { WatchlistProvider } from "../components/watchlist/WatchlistContext";
import { useWorkspaceHistory } from "../hooks/useWorkspaceHistory";
import { MarketOverview, type RadarBoardFilter } from "../pages/MarketOverview";
import { MultibaggerPage } from "../pages/Multibagger";
import { RadarPage } from "../pages/Radar";
import { QuantStrategyPage } from "../pages/QuantStrategy";
import { WatchlistPage } from "../pages/Watchlist";
import { DailyReportPage } from "../pages/DailyReport";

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
  marketOverviewLoader?: GlobalObservationLoader;
  radarLoader?: RadarLoader;
  potentialLoader?: PotentialLoader;
  quantLoader?: QuantDashboardLoader;
}

export function App({ marketOverviewLoader, radarLoader, potentialLoader, quantLoader }: AppProps) {
  const { workspace: activeWorkspace, navigate } = useWorkspaceHistory();
  const [radarFilter, setRadarFilter] = useState<RadarBoardFilter | null>(loadRadarFilter);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const openRadar = (filter: RadarBoardFilter) => {
    setRadarFilter(filter);
    try { window.sessionStorage.setItem(RADAR_FILTER_KEY, JSON.stringify(filter)); } catch { /* Optional persistence. */ }
    navigate("radar");
  };
  const clearRadarFilter = () => {
    setRadarFilter(null);
    try { window.sessionStorage.removeItem(RADAR_FILTER_KEY); } catch { /* Optional persistence. */ }
  };
  const openRadarWithoutFilter = () => {
    clearRadarFilter();
    navigate("radar");
  };

  return (
    <WatchlistProvider>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand-block"><span className="brand-mark" aria-hidden="true"><ChartNoAxesCombined size={20} strokeWidth={2} /></span><div><h2>NOVAE</h2><p>A股投研观察台</p></div></div>
          <WorkspaceNavigation activeWorkspace={activeWorkspace} onNavigate={navigate} />
          <div className="sidebar-foot"><span className="environment-dot" aria-hidden="true" /><span>独立运行环境</span></div>
        </aside>
        <div className="workspace">
          {activeWorkspace === "overview" ? <MarketOverview loadObservation={marketOverviewLoader} onOpenDailyReport={() => navigate("daily")} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "radar" ? <RadarPage boardFilter={radarFilter} onClearBoardFilter={clearRadarFilter} loadRanking={radarLoader} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "quant" ? <QuantStrategyPage loadDashboard={quantLoader} /> : null}
          {activeWorkspace === "potential" ? <MultibaggerPage loadRanking={potentialLoader} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "watchlist" ? <WatchlistPage loadRadar={radarLoader} loadPotential={potentialLoader} onOpenRadar={openRadarWithoutFilter} onOpenSettings={() => setSettingsOpen(true)} /> : null}
          {activeWorkspace === "daily" ? <DailyReportPage onOpenSettings={() => setSettingsOpen(true)} /> : null}
        </div>
      </div>
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </WatchlistProvider>
  );
}
