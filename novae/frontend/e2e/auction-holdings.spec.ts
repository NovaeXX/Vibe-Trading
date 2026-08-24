import { expect, test, type Page } from "@playwright/test";

import { auctionPerformancePreview, auctionStagePreview } from "../src/dev/auctionStagePreview";

async function prepareAuctionPage(page: Page, openHoldings = true) {
  const snapshot = auctionStagePreview("closed");
  const seedTrades = [...snapshot.data.trade_rows];
  snapshot.data.trade_rows = Array.from({ length: 16 }, (_, index) => ({
    ...seedTrades[index % seedTrades.length],
    id: "e2e-trade-" + index,
  }));
  const seedReviewRows = [...snapshot.data.review_rows];
  snapshot.data.review_rows = Array.from({ length: 16 }, (_, index) => {
    const seed = seedReviewRows[index % seedReviewRows.length];
    const code = String(100000 + index);
    return {
      ...seed,
      signal: { ...seed.signal, id: "e2e-signal-" + index, code },
      quote: seed.quote ? { ...seed.quote, code } : null,
      trade: null,
    };
  });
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
  if (openHoldings) {
    await page.getByRole("button", { name: /查看持仓中的/ }).click();
  }

  return { performance };
}

async function swipeUp(page: Page, x: number, startY: number, distance: number) {
  const session = await page.context().newCDPSession(page);
  await session.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x, y: startY }],
  });
  for (let step = 1; step <= 4; step += 1) {
    await session.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x, y: startY - (distance * step) / 4 }],
    });
  }
  await session.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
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
  await expect(cards.first()).toContainText("买入 / 当前价");
  await expect(cards.first()).toContainText("+2.40%");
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
  await expect(rows.first()).toContainText("+2.40%");
  await expect(rows.first().locator("td")).toHaveCount(8);
  expect((await tableWrap.boundingBox())?.height ?? 0).toBeGreaterThan(100);
});

test("mobile sold count opens the completed trade details", async ({ page }) => {
  const { performance } = await prepareAuctionPage(page, false);

  await page.getByRole("button", { name: /查看已卖出的/ }).click();

  const dialog = page.locator(".auction-holdings-dialog");
  const cards = dialog.locator(".auction-trade-card");
  await expect(dialog.getByRole("heading", { name: "已卖出明细" })).toBeVisible();
  await expect(cards).toHaveCount(performance.completed_trade_count);
  await expect(cards.first()).toContainText(performance.closed_trades[0].name);
  await expect(cards.first()).toContainText("策略收益");
});


test("mobile review list scrolls when the gesture starts in the header", async ({ page }) => {
  await prepareAuctionPage(page, false);

  const pageRoot = page.locator(".auction-page");
  const heading = page.locator(".auction-heading");
  const viewport = page.locator(".mobile-ranking-viewport");
  await expect(viewport).toBeVisible();

  const box = await heading.boundingBox();
  expect(box).not.toBeNull();
  await swipeUp(page, (box?.x ?? 0) + 24, (box?.y ?? 0) + 32, 120);

  await expect.poll(() => viewport.evaluate((element) => element.scrollTop)).toBeGreaterThan(8);
  await expect(pageRoot).toHaveAttribute("data-list-scrolled", "true");
  await expect(heading).toBeHidden();
});

test("mobile trade history scrolls from the header and collapses page chrome", async ({ page }) => {
  await prepareAuctionPage(page, false);
  await page.getByRole("tab", { name: "交易记录" }).click();

  const pageRoot = page.locator(".auction-page");
  const heading = page.locator(".auction-heading");
  const viewport = page.locator(".auction-trade-cards");
  await expect(viewport).toBeVisible();
  await expect(page.getByText("仅为策略模拟成交，不代表券商真实交易")).toHaveCount(0);
  await expect(heading.locator("dt", { hasText: "模拟持仓" })).toHaveCount(0);

  const box = await heading.boundingBox();
  expect(box).not.toBeNull();
  await swipeUp(page, (box?.x ?? 0) + 24, (box?.y ?? 0) + 32, 120);

  await expect.poll(() => viewport.evaluate((element) => element.scrollTop)).toBeGreaterThan(8);
  await expect(pageRoot).toHaveAttribute("data-list-scrolled", "true");
  await expect(heading).toBeHidden();
});
