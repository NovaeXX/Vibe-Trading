import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import type { WorkspaceId } from "../../hooks/useWorkspaceHistory";
import { WorkspaceNavigation } from "./WorkspaceNavigation";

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
    expect(screen.getByRole("navigation", { name: "移动端主导航" }).querySelectorAll("button")).toHaveLength(5);

    await user.click(screen.getByRole("button", { name: "实时雷达" }));
    expect(screen.getByRole("button", { name: "实时雷达" })).toHaveAttribute("aria-current", "page");
  });
});
