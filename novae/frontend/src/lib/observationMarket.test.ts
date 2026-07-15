import { describe, expect, it } from "vitest";

import type { IndustryIndexSummary, ObservationValue } from "./api";
import {
  OBSERVATION_MARKET_KEY,
  filterObservationsForMarket,
  projectIndustryForMarket,
  resolveInitialObservationMarket,
  storeObservationMarket,
} from "./observationMarket";


function memoryStorage(initial?: string) {
  const values = new Map<string, string>();
  if (initial) values.set(OBSERVATION_MARKET_KEY, initial);
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  };
}

const summary = {
  id: "cpo",
  name: "CPO",
  value: 1010,
  change_pct: 1,
  market: null,
  unit: "点",
  stamp: {
    source: "novae_basket",
    as_of: "2026-07-15T02:00:00Z",
    availability: "live",
    delay_minutes: 0,
    message: null,
  },
  category: "高速互联",
  method: "novae_basket",
  markets: ["US", "A"],
  coverage_pct: 100,
  missing_markets: [],
  market_summaries: [
    {
      id: "cpo:US",
      name: "CPO",
      value: 980,
      change_pct: -2,
      market: "US",
      unit: "点",
      method: "novae_basket",
      coverage_pct: 100,
      stamp: {
        source: "novae_basket:tencent",
        as_of: "2026-07-15T02:00:00Z",
        availability: "live",
        delay_minutes: 0,
        message: null,
      },
    },
    {
      id: "cpo:A",
      name: "CPO",
      value: 1040,
      change_pct: 4,
      market: "A",
      unit: "点",
      method: "novae_basket",
      coverage_pct: 100,
      stamp: {
        source: "novae_basket:tencent",
        as_of: "2026-07-15T02:00:00Z",
        availability: "live",
        delay_minutes: 0,
        message: null,
      },
    },
  ],
} satisfies IndustryIndexSummary;

describe("observation market preference", () => {
  it("prefers a valid stored market and persists manual changes", () => {
    const storage = memoryStorage("KR");

    expect(resolveInitialObservationMarket(storage, new Date("2026-07-15T02:00:00Z"))).toBe("KR");
    storeObservationMarket(storage, "JP");
    expect(resolveInitialObservationMarket(storage, new Date("2026-07-15T02:00:00Z"))).toBe("JP");
  });

  it("defaults to A or US only during that market's weekday session", () => {
    expect(resolveInitialObservationMarket(memoryStorage(), new Date("2026-07-15T02:00:00Z"))).toBe("A");
    expect(resolveInitialObservationMarket(memoryStorage(), new Date("2026-07-15T14:00:00Z"))).toBe("US");
    expect(resolveInitialObservationMarket(memoryStorage(), new Date("2026-07-15T08:00:00Z"))).toBe("ALL");
  });

  it("projects the selected market's independently calculated value", () => {
    expect(projectIndustryForMarket(summary, "ALL")).toBe(summary);
    expect(projectIndustryForMarket(summary, "A")?.change_pct).toBe(4);
    expect(projectIndustryForMarket(summary, "A")?.markets).toEqual(["A"]);
    expect(projectIndustryForMarket(summary, "JP")).toBeNull();
  });

  it("keeps global factors in ALL and limits VIX to ALL and US", () => {
    const values = [
      { ...summary, id: "brent", name: "布伦特原油", market: null },
      { ...summary, id: "dollar-index", name: "美元指数", market: null },
      { ...summary, id: "gold", name: "黄金", market: null },
      { ...summary, id: "silver", name: "白银", market: null },
      { ...summary, id: "treasury-10y", name: "美国10年期国债", market: null },
      { ...summary, id: "vix", name: "恐慌指数", market: null },
      { ...summary, id: "shanghai", name: "上证指数", market: "A" },
      { ...summary, id: "sp500", name: "标普500", market: "US" },
    ] as ObservationValue[];

    expect(filterObservationsForMarket(values, "A").map((item) => item.id)).toEqual([
      "shanghai",
    ]);
    expect(filterObservationsForMarket(values, "US").map((item) => item.id)).toEqual([
      "vix",
      "sp500",
    ]);
    expect(filterObservationsForMarket(values, "ALL")).toEqual(values);
  });
});
