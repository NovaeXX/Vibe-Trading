import { expect, test, type Page } from "@playwright/test";

import { auctionPerformancePreview, auctionStagePreview } from "../src/dev/auctionStagePreview";

async function prepareAuctionPage(page: Page) {
  const snapshot = auctionStagePreview("closed");
  const performance = auctionPerformancePreview();

  await page.addInitScript(() => {
    window.localStorage.setItem("novae.radar.mode.v1", "auction");
  });
  await page.route("**/api/novae/v1/radar/auction/performance", async (route) => {
    await route.fulfill({ json: performance });
  });
  await page.route("**/api/novae/v1/radar/auction", async (route) => {
    await route.fulfill({ json: snapshot });
  });
  await page.route("**/api/novae/v1/watchlists", async (route) => {
    await route.fulfill({ json: { market: "A", name: "watchlist", items: [] } });
  });

  await page.goto("/?view=radar");
  await page.locator(".auction-performance-holdings button").click();

  return { performance };
}

test("mobile holdings opens with visible trade cards and position details", async ({ page }) => {
  const { performance } = await prepareAuctionPage(page);

  const dialog = page.locator(".auction-holdings-dialog");
  const list = dialog.locator(".auction-trade-cards");
  const cards = list.locator(".auction-trade-card");
  await expect(dialog).toBeVisible();
  await expect(cards).toHaveCount(performance.open_trade_count);
  await expect(cards.first()).toBeVisible();
  await expect(cards.first()).toContainText(performance.open_trades[0].name);
  await expect(cards.first()).toContainText(performance.open_trades[0].code);
  await expect(cards.first().locator("dt")).toHaveCount(3);
  await expect(cards.first().locator("dd")).toHaveCount(3);
  expect((await list.boundingBox())?.height ?? 0).toBeGreaterThan(100);
});

test("desktop holdings opens with a visible trade table", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { performance } = await prepareAuctionPage(page);

  const dialog = page.locator(".auction-holdings-dialog");
  const tableWrap = dialog.locator(".auction-trade-table-wrap");
  const rows = tableWrap.locator("tbody tr");
  await expect(dialog).toBeVisible();
  await expect(rows).toHaveCount(performance.open_trade_count);
  await expect(rows.first()).toContainText(performance.open_trades[0].name);
  await expect(rows.first().locator("td")).toHaveCount(8);
  expect((await tableWrap.boundingBox())?.height ?? 0).toBeGreaterThan(100);
});
