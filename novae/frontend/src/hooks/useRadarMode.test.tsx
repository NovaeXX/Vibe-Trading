import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useRadarMode } from "./useRadarMode";

describe("useRadarMode", () => {
  it("defaults to trend and remembers the last valid mode", () => {
    const first = renderHook(() => useRadarMode());

    expect(first.result.current.mode).toBe("trend");
    act(() => first.result.current.setMode("auction"));
    expect(window.localStorage.getItem("novae.radar.mode.v1")).toBe("auction");

    first.unmount();
    const restored = renderHook(() => useRadarMode());
    expect(restored.result.current.mode).toBe("auction");
  });

  it("falls back to trend when storage is damaged", () => {
    window.localStorage.setItem("novae.radar.mode.v1", "unknown");

    const { result } = renderHook(() => useRadarMode());

    expect(result.current.mode).toBe("trend");
  });
});
