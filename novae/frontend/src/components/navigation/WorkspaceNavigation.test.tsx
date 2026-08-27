import { readFileSync } from "node:fs";

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceId } from "../../hooks/useWorkspaceHistory";
import { WorkspaceNavigation } from "./WorkspaceNavigation";

const styles = readFileSync("src/styles.css", "utf8");

function lastCssRule(selector: string) {
  const escapedSelector = selector.replace(/[.*+?^$()|[\]\\{}]/g, "\\$&");
  return [...styles.matchAll(new RegExp(escapedSelector + "\\s*\\{([^}]*)\\}", "gs"))].at(-1)?.[1] ?? "";
}

type MediaController = {
  setMatches: (matches: boolean) => void;
  restore: () => void;
};

function installMatchMedia(matches = false): MediaController {
  const listeners = new Set<(event: MediaQueryListEvent) => void>();
  const original = window.matchMedia;
  const mediaQuery = {
    media: "(max-width: 767px)",
    matches,
    onchange: null,
    addEventListener: (_: "change", listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
    removeEventListener: (_: "change", listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
    addListener: (listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
    removeListener: (listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
    dispatchEvent: () => true,
  } as MediaQueryList;
  window.matchMedia = () => mediaQuery;

  return {
    setMatches(next) {
      Object.defineProperty(mediaQuery, "matches", { configurable: true, value: next });
      listeners.forEach((listener) => listener({ matches: next, media: mediaQuery.media } as MediaQueryListEvent));
    },
    restore() {
      window.matchMedia = original;
    },
  };
}

function NavigationHarness() {
  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>("overview");
  return <WorkspaceNavigation activeWorkspace={activeWorkspace} onNavigate={setActiveWorkspace} />;
}

describe("WorkspaceNavigation", () => {
  let media: MediaController | undefined;

  afterEach(() => media?.restore());

  it("switches from the desktop rail to five accessible mobile targets", async () => {
    media = installMatchMedia(false);
    const user = userEvent.setup();
    render(<NavigationHarness />);

    expect(screen.getByRole("navigation", { name: "工作区主导航" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "市场总览" })).toHaveAttribute("aria-current", "page");

    act(() => media?.setMatches(true));
    const mobileNavigation = screen.getByRole("navigation", { name: "移动端主导航" });
    const targets = [...mobileNavigation.querySelectorAll("button")];
    expect(targets).toHaveLength(5);
    expect(targets.map((target) => target.getAttribute("aria-label"))).toEqual([
      "短线",
      "长线",
      "行情",
      "量化",
      "自选",
    ]);
    expect(screen.getByRole("button", { name: "行情" })).toHaveAttribute("data-prominent", "true");

    await user.click(screen.getByRole("button", { name: "短线" }));
    expect(screen.getByRole("button", { name: "短线" })).toHaveAttribute("aria-current", "page");
  });

  it("maps the daily report to the mobile market entry and returns to overview", async () => {
    media = installMatchMedia(true);
    const user = userEvent.setup();
    const onNavigate = vi.fn();

    render(<WorkspaceNavigation activeWorkspace="daily" onNavigate={onNavigate} />);

    const marketEntry = screen.getByRole("button", { name: "行情" });
    expect(marketEntry).toHaveAttribute("aria-current", "page");
    await user.click(marketEntry);
    expect(onNavigate).toHaveBeenCalledWith("overview");
  });

  it("keeps the mobile dock inset, transparent outside, and evenly spaced inside", () => {
    const appShellRule = lastCssRule(".app-shell");
    expect(appShellRule).toContain("padding-bottom: 0");

    const shellRule = lastCssRule(".sidebar");
    expect(shellRule).toContain("width: auto");
    expect(shellRule).toContain("border: 0");
    expect(shellRule).toContain("background: transparent");

    const dockRule = lastCssRule(".workspace-navigation");
    expect(dockRule).toContain("grid-template-columns: repeat(5, minmax(0, 1fr))");
    expect(dockRule).toContain("border-radius: 18px");
    expect(dockRule).toContain("background: rgba(4, 23, 25, 0.64)");
    expect(dockRule).toContain("backdrop-filter: blur(20px)");

    const itemRule = lastCssRule(".workspace-navigation .navigation-item");
    expect(itemRule).toContain("min-width: 0");
    expect(itemRule).toContain("gap: 8px");
    expect(itemRule).toContain("margin: 2px 4px");

    const prominentRule = lastCssRule('.workspace-navigation .navigation-item[data-prominent="true"]');
    expect(prominentRule).toContain("top: -7px");
    expect(prominentRule).toContain("width: min(64px, calc(100% - 8px))");
    expect(prominentRule).toContain("aspect-ratio: 1");
    expect(prominentRule).toContain("transform: translateY(-16px)");
    expect(prominentRule).toContain("background: rgba(15, 45, 41, 0.6)");
    expect(prominentRule).toContain("backdrop-filter: blur(20px)");

    const rankingPageRule = lastCssRule(".ranking-page");
    expect(rankingPageRule).toContain("padding-bottom: calc(96px + env(safe-area-inset-bottom))");
  });
});
