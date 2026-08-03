import { useCallback, useState } from "react";

export type RadarMode = "trend" | "auction";

const RADAR_MODE_KEY = "novae.radar.mode.v1";

function readRadarMode(): RadarMode {
  try {
    const stored = window.localStorage.getItem(RADAR_MODE_KEY);
    return stored === "auction" || stored === "trend" ? stored : "trend";
  } catch {
    return "trend";
  }
}

export function useRadarMode() {
  const [mode, setModeState] = useState<RadarMode>(readRadarMode);
  const setMode = useCallback((next: RadarMode) => {
    setModeState(next);
    try {
      window.localStorage.setItem(RADAR_MODE_KEY, next);
    } catch {
      // Local persistence is optional; the active session remains usable.
    }
  }, []);

  return { mode, setMode };
}
