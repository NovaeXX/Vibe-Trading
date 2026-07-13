import { useEffect, useState } from "react";

import {
  DEFAULT_RANKING_FILTERS,
  type RankingFilters,
} from "../components/ranking/FilterBar";
import type { RankingSort } from "../components/ranking/RankingTable";

interface StoredPreferences {
  filters: RankingFilters;
  sort: RankingSort | null;
  scrollOffset: number;
}

const defaults: StoredPreferences = {
  filters: DEFAULT_RANKING_FILTERS,
  sort: null,
  scrollOffset: 0,
};

function readPreferences(key: string): StoredPreferences {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw) as Partial<StoredPreferences>;
    return {
      filters: { ...DEFAULT_RANKING_FILTERS, ...parsed.filters },
      sort: parsed.sort ?? null,
      scrollOffset: Number.isFinite(parsed.scrollOffset) ? parsed.scrollOffset! : 0,
    };
  } catch {
    return defaults;
  }
}

export function useRankingPreferences(workspace: "radar" | "potential" | "watchlist") {
  const key = `novae:ranking-preferences:${workspace}`;
  const [preferences, setPreferences] = useState<StoredPreferences>(() =>
    readPreferences(key),
  );

  useEffect(() => {
    try {
      window.localStorage.setItem(key, JSON.stringify(preferences));
    } catch {
      // Local persistence is optional; the workspace remains usable in memory.
    }
  }, [key, preferences]);

  return {
    ...preferences,
    setFilters: (filters: RankingFilters) =>
      setPreferences((current) => ({ ...current, filters })),
    setSort: (sort: RankingSort | null) =>
      setPreferences((current) =>
        current.sort?.columnId === sort?.columnId &&
        current.sort?.direction === sort?.direction
          ? current
          : { ...current, sort },
      ),
    setScrollOffset: (scrollOffset: number) =>
      setPreferences((current) =>
        Math.abs(current.scrollOffset - scrollOffset) < 1
          ? current
          : { ...current, scrollOffset },
      ),
  };
}
