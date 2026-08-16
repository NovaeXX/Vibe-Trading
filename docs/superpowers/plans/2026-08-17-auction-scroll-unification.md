# Auction Scroll Unification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every auction-board result view one consistent mobile scroll-collapse interaction, including gestures that begin in the header.

**Architecture:** The page owns the active scroll viewport reference and shared offset state. Ranking and trade-history renderers expose their viewport through a ref; page-level touch handling forwards vertical movement from page chrome while leaving native list scrolling intact.

**Tech Stack:** React 19, TypeScript, Vitest, Testing Library, Playwright, CSS.

## Global Constraints

- Do not change backend APIs or auction strategy behavior.
- Preserve virtualized ranking rendering.
- Use an 8 px vertical gesture threshold.
- Ignore horizontal-dominant gestures.
- Preserve the existing untracked `novae/frontend/pnpm-workspace.yaml`.

---

### Task 1: Lock the contract with tests

**Files:**
- Modify: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Modify: `novae/frontend/e2e/auction-holdings.spec.ts`

**Interfaces:**
- Consumes: `AuctionBoardPage`, preview fixtures, mocked API routes.
- Produces: regression coverage for copy removal, trade scrolling, and header-origin touch scrolling.

- [ ] Assert the disclaimer and heading simulated-holdings metric are absent.
- [ ] Scroll the trade-history viewport and expect `data-list-scrolled="true"`.
- [ ] Drag from `.auction-heading` and verify the active viewport scrolls beyond 8 px.
- [ ] Run focused tests and confirm failure before implementation.

### Task 2: Expose active scroll viewports

**Files:**
- Modify: `novae/frontend/src/components/ranking/RankingTable.tsx`
- Modify: `novae/frontend/src/components/ranking/MobileRankingList.tsx`
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`

**Interfaces:**
- Consumes: `scrollViewportRef?: RefObject<HTMLDivElement | null>`.
- Produces: the active viewport element for page-level gesture forwarding.

- [ ] Add the optional viewport ref to ranking props.
- [ ] Merge the external ref with existing internal refs.
- [ ] Add the same ref and scroll callback contract to `AuctionTradeHistory`.
- [ ] Pass one page-owned ref to the rendered list.
- [ ] Run focused component tests.

### Task 3: Forward header-origin vertical gestures

**Files:**
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/styles.css`

**Interfaces:**
- Consumes: the page element and active list viewport ref.
- Produces: vertical movement forwarded only when touch begins outside the viewport.

- [ ] Register non-passive touch listeners on the page.
- [ ] Activate after 8 px when vertical movement dominates.
- [ ] Apply Y deltas to `activeViewport.scrollTop`.
- [ ] Reset shared offset when changing closed-state tabs.
- [ ] Remove duplicated disclaimer and heading metric.
- [ ] Align trade-history flex sizing with ranking lists.

### Task 4: Verify and ship

**Files:**
- Test: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Test: `novae/frontend/e2e/auction-holdings.spec.ts`

**Interfaces:**
- Consumes: completed frontend implementation.
- Produces: tested production release.

- [ ] Run focused and full Vitest suites.
- [ ] Run Playwright mobile tests.
- [ ] Run the production build and dependency audit.
- [ ] Exclude `pnpm-workspace.yaml` from staging.
- [ ] Commit, deploy atomically, and repeat the gesture against production.

