import {
  LayoutDashboard,
  ChartNoAxesCombined,
  Newspaper,
  Radar,
  Star,
  Telescope,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";

import type { WorkspaceId } from "../../hooks/useWorkspaceHistory";

type NavigationItem = {
  id: WorkspaceId;
  label: string;
  icon: LucideIcon;
};

const desktopNavigation: NavigationItem[] = [
  { id: "overview", label: "市场总览", icon: LayoutDashboard },
  { id: "radar", label: "实时雷达", icon: Radar },
  { id: "quant", label: "量化模拟", icon: ChartNoAxesCombined },
  { id: "potential", label: "高倍潜力", icon: Telescope },
  { id: "watchlist", label: "自选股", icon: Star },
  { id: "daily", label: "每日日报", icon: Newspaper },
];

const mobileNavigation: NavigationItem[] = [
  { id: "radar", label: "短线", icon: Radar },
  { id: "potential", label: "长线", icon: Telescope },
  { id: "overview", label: "行情", icon: LayoutDashboard },
  { id: "quant", label: "量化", icon: ChartNoAxesCombined },
  { id: "watchlist", label: "自选", icon: Star },
];

function useMobileNavigation() {
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 767px)").matches
      : false,
  );

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mediaQuery = window.matchMedia("(max-width: 767px)");
    const onChange = () => setIsMobile(mediaQuery.matches);
    onChange();
    mediaQuery.addEventListener?.("change", onChange);
    return () => mediaQuery.removeEventListener?.("change", onChange);
  }, []);

  return isMobile;
}

interface WorkspaceNavigationProps {
  activeWorkspace: WorkspaceId;
  onNavigate: (workspace: WorkspaceId) => void;
}

export function WorkspaceNavigation({
  activeWorkspace,
  onNavigate,
}: WorkspaceNavigationProps) {
  const isMobile = useMobileNavigation();

  return (
    <nav
      className="workspace-navigation primary-navigation"
      aria-label={isMobile ? "移动端主导航" : "工作区主导航"}
    >
      {(isMobile ? mobileNavigation : desktopNavigation).map((item) => {
        const Icon = item.icon;
        const active = item.id === activeWorkspace
          || (isMobile && item.id === "overview" && activeWorkspace === "daily");
        return (
          <button
            className="navigation-item"
            data-active={active}
            data-prominent={isMobile && item.id === "overview"}
            key={item.id}
            type="button"
            aria-label={item.label}
            aria-current={active ? "page" : undefined}
            title={item.label}
            onClick={() => onNavigate(item.id)}
          >
            <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
            <span>{item.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
