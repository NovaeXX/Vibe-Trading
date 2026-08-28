import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { SourceHealth } from "./SourceHealth";


it("pairs degraded source color with explicit backfill text", () => {
  render(<SourceHealth health={{
    state: "degraded", pluginLastBatchAt: null, wsLastEventAt: null,
    droppedCount: 2, timestampRegressions: 0, restBackfillRequired: true,
    fallbackActive: false, securityMasterSnapshotId: null,
    level2State: "unavailable", level2LastBatchAt: null,
  }} />);
  expect(screen.getByText("实时行情正在补洞")).toBeInTheDocument();
  expect(screen.getByText("补洞完成前不模拟成交")).toBeInTheDocument();
  expect(screen.getByRole("status").closest("details")).toHaveAttribute(
    "data-state", "stale"
  );
});
