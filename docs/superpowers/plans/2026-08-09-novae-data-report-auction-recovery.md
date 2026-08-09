# NOVAE Data, Report, and Auction Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restore complete stock and auction evidence, make the daily report user-generated and A-share focused, and persist multi-stock auction trade outcomes.

**Architecture:** Preserve the existing FastAPI/React boundaries. Add focused provider and service helpers for same-source sector resolution, dragon-tiger seats, report target enrichment, and auction trade lifecycle; keep public API compatibility where possible and migrate persisted contracts explicitly.

**Tech Stack:** Python 3.12 test runtime, FastAPI, Pydantic, SQLite, React 19, TypeScript, Vitest, pytest.

## Global Constraints

- No sample, random, or fabricated market data.
- Eastmoney requests remain serialized, rate-limited, cached, and explicitly degraded.
- User API keys stay browser-local; no credentials enter Git or logs.
- Preserve the current Chinese dark-green design and mobile compatibility.
- Work only under `novae/` plus current design/plan/context documentation.
- Execute inline to control token use; use at most one final independent reviewer.

---

### Task 1: Stock detail score contract

**Files:**
- Modify: `novae/backend/src/novae_api/services/decision_snapshot.py`
- Modify: `novae/backend/src/novae_api/models/decision.py`
- Modify: `novae/frontend/src/components/stock/StockDrawer.tsx`
- Test: `novae/backend/tests/services/test_decision_snapshot.py`
- Test: `novae/frontend/src/components/stock/StockDrawer.test.tsx`

- [ ] Write failing tests proving a decision snapshot has a total whenever at least one weighted dimension exists and missing history is rendered as “样本不足”.
- [ ] Run the targeted tests and confirm the exact failures.
- [ ] Add dimension status metadata and render declared dimensions without empty slots.
- [ ] Run targeted backend/frontend tests and commit the stable slice.

### Task 2: Same-source sector, partial fund, and dragon-tiger evidence

**Files:**
- Modify: `novae/backend/src/novae_api/providers/astock/sina_signals.py`
- Modify: `novae/backend/src/novae_api/providers/astock/eastmoney_signals.py`
- Modify: `novae/backend/src/novae_api/models/signals.py`
- Modify: `novae/backend/src/novae_api/services/auction_observation.py`
- Modify: `novae/backend/src/novae_api/services/auction_pipeline.py`
- Modify: `novae/backend/src/novae_api/scoring/auction_observation.py`
- Modify: `novae/backend/src/novae_api/scoring/auction_board.py`
- Test: matching provider, scoring, observation, and pipeline test modules.

- [ ] Write failing tests for code-based Sina board resolution, partial popularity/fund scoring, and institutional seat aggregation.
- [ ] Run tests red.
- [ ] Expose cached symbol-industry mapping, enrich dragon-tiger summaries with seat totals, and wire evidence into both closed observation and formal scoring.
- [ ] Keep missing reasons and coverage granular; run targeted tests and commit.

### Task 3: Final auction snapshots and trade lifecycle

**Files:**
- Modify: `novae/backend/src/novae_api/providers/astock/auction.py`
- Modify: `novae/backend/src/novae_api/services/auction_runtime.py`
- Modify: `novae/backend/src/novae_api/services/auction_execution.py`
- Modify: `novae/backend/src/novae_api/services/auction_outcome.py`
- Modify: `novae/backend/src/novae_api/storage/database.py`
- Modify: `novae/backend/src/novae_api/storage/auction_signals.py`
- Modify: `novae/backend/src/novae_api/models/auction.py`
- Test: auction quote, runtime, execution, outcome, storage, and API tests.

- [ ] Write failing tests for a 09:24:30 fallback snapshot, immutable first ALLOW entry, T+1 exit rules, and persisted completed trades.
- [ ] Run tests red.
- [ ] Implement cached final-window snapshots and versioned trade lifecycle persistence.
- [ ] Wire outcome backfill/monitoring into the runtime once per relevant stage; run targeted tests and commit.

### Task 4: User-generated A-share summary report

**Files:**
- Modify: `novae/backend/src/novae_api/models/news_report.py`
- Modify: `novae/backend/src/novae_api/services/news_events.py`
- Modify: `novae/backend/src/novae_api/services/news_ai_analysis.py`
- Modify: `novae/backend/src/novae_api/services/daily_report.py`
- Modify: `novae/backend/src/novae_api/services/news_report_renderer.py`
- Modify: `novae/frontend/src/components/report/NewsReport.tsx`
- Modify: `novae/frontend/src/pages/DailyReport.tsx`
- Modify: `novae/deploy/novae-daily-report.timer`
- Test: news event, AI analysis, daily report, report route, and frontend report tests.

- [ ] Write failing tests proving copper research maps to catalog A-share leaders, source organizations are excluded as impact targets, facts-only output does not overwrite the last report, and page entry never starts generation.
- [ ] Run tests red.
- [ ] Add catalog-backed target candidates and a two-section structured report contract.
- [ ] Require successful AI analysis for a new report, update Chinese UI, and mark the timer unit as disabled-by-policy for deployment.
- [ ] Run targeted tests and commit.

### Task 5: Auction UI consolidation

**Files:**
- Modify: `novae/frontend/src/pages/AuctionBoard.tsx`
- Modify: `novae/frontend/src/components/auction/AuctionPerformance.tsx`
- Modify: `novae/frontend/src/styles.css`
- Test: `novae/frontend/src/pages/AuctionBoard.test.tsx`
- Test: `novae/frontend/src/components/auction/AuctionPerformance.test.tsx`

- [ ] Write failing tests for existing underlined pool tabs and a single stage-specific score panel.
- [ ] Run tests red.
- [ ] Replace pool controls with shared tab styling and remove duplicate score presentation.
- [ ] Run targeted tests and commit.

### Task 6: Full verification and production deployment

**Files:**
- Modify: `design-qa.md`
- Modify: `NOVAE_PROJECT_CONTEXT.md`

- [ ] Run backend full pytest, frontend full Vitest, TypeScript check, production build, and `git diff --check`.
- [ ] Run one bounded independent code review and fix confirmed findings.
- [ ] Start a static local preview, perform one under-10-second in-app browser health check, then capture desktop plus 320/390/430px key states without repeated retries.
- [ ] Commit QA evidence, deploy an atomic release, disable `novae-daily-report.timer`, restart only `novae-api.service`, and verify public APIs and production assets.
