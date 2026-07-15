import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  readWorkspace,
  useWorkspaceHistory,
} from "./useWorkspaceHistory";

describe("useWorkspaceHistory", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
  });

  it("uses overview for a missing or invalid URL workspace", () => {
    expect(readWorkspace("")).toBe("overview");
    expect(readWorkspace("?view=not-a-workspace")).toBe("overview");
  });

  it("keeps a configured default workspace when the URL has no valid view", () => {
    window.history.replaceState({}, "", "/?view=not-a-workspace");
    const { result } = renderHook(() => useWorkspaceHistory("daily"));

    expect(result.current.workspace).toBe("daily");
    expect(window.location.search).toBe("?view=daily");
  });

  it("pushes a changed workspace once and restores the browser location on popstate", () => {
    window.history.replaceState({}, "", "/?view=radar");
    const { result } = renderHook(() => useWorkspaceHistory());

    expect(result.current.workspace).toBe("radar");

    act(() => result.current.navigate("watchlist"));
    expect(window.location.search).toBe("?view=watchlist");
    const historyLength = window.history.length;

    act(() => result.current.navigate("watchlist"));
    expect(window.history.length).toBe(historyLength);

    act(() => {
      window.history.replaceState({}, "", "/?view=radar");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(result.current.workspace).toBe("radar");
  });
});
