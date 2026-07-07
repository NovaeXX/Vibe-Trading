import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Reports } from "../Reports";

const apiMock = vi.hoisted(() => ({
  listRuns: vi.fn(),
  listSwarmRuns: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: apiMock,
}));

describe("Reports page", () => {
  beforeEach(() => {
    apiMock.listRuns.mockReset();
    apiMock.listSwarmRuns.mockReset();
    apiMock.listSwarmRuns.mockResolvedValue([]);
  });

  it("lists backtest and Berkshire reports newest first with detail links", async () => {
    apiMock.listRuns.mockResolvedValue([
      {
        run_id: "old-report",
        status: "success",
        created_at: "2026-06-01T00:00:00Z",
        prompt: "Old report",
        codes: ["MSFT"],
        total_return: 0.05,
        sharpe: 1.1,
      },
      {
        run_id: "chat-only",
        status: "success",
        created_at: "2026-06-03T00:00:00Z",
        prompt: "No metrics",
        codes: [],
      },
      {
        run_id: "new-report",
        status: "success",
        created_at: "2026-06-04T00:00:00Z",
        prompt: "New report",
        codes: ["AAPL"],
        total_return: 0.12,
        sharpe: 1.8,
      },
    ]);
    apiMock.listSwarmRuns.mockResolvedValue([
      {
        id: "non-berkshire-swarm",
        preset_name: "generic_research_team",
        status: "completed",
        created_at: "2026-06-05T00:00:00Z",
        task_count: 2,
        completed_count: 2,
      },
      {
        id: "berkshire-industry",
        preset_name: "berkshire_industry_research",
        status: "completed",
        created_at: "2026-06-06T00:00:00Z",
        task_count: 3,
        completed_count: 3,
      },
    ]);

    render(<Reports />, { wrapper: MemoryRouter });

    expect(await screen.findByText("回测报告库")).toBeInTheDocument();
    expect(apiMock.listRuns).toHaveBeenCalledWith(100);
    expect(apiMock.listSwarmRuns).toHaveBeenCalled();
    expect(screen.queryByText("chat-only")).not.toBeInTheDocument();
    expect(screen.queryByText("non-berkshire-swarm")).not.toBeInTheDocument();
    const reportRunLinks = screen.getAllByRole("link", { name: /(?:-report|berkshire-industry)$/ });
    expect(reportRunLinks[0]).toHaveAttribute("href", "/berkshire/reports/berkshire-industry");
    expect(reportRunLinks[1]).toHaveAttribute("href", "/runs/new-report");
    expect(reportRunLinks[2]).toHaveAttribute("href", "/runs/old-report");
    const fullReportLinks = screen.getAllByRole("link", { name: "完整报告" });
    expect(fullReportLinks[0]).toHaveAttribute("href", "/berkshire/reports/berkshire-industry");
    expect(fullReportLinks[1]).toHaveAttribute("href", "/runs/new-report");
    expect(fullReportLinks[2]).toHaveAttribute("href", "/runs/old-report");
  });

  it("filters reports by search text", async () => {
    apiMock.listRuns.mockResolvedValue([
      {
        run_id: "aapl-report",
        status: "success",
        created_at: "2026-06-04T00:00:00Z",
        prompt: "Apple strategy",
        codes: ["AAPL"],
        total_return: 0.12,
      },
      {
        run_id: "msft-report",
        status: "success",
        created_at: "2026-06-03T00:00:00Z",
        prompt: "Microsoft strategy",
        codes: ["MSFT"],
        total_return: 0.08,
      },
    ]);

    render(<Reports />, { wrapper: MemoryRouter });
    await screen.findByText("aapl-report");

    fireEvent.change(screen.getByPlaceholderText("搜索运行 ID、提示词、标的、状态..."), {
      target: { value: "MSFT" },
    });

    expect(screen.queryByText("aapl-report")).not.toBeInTheDocument();
    expect(screen.getByText("msft-report")).toBeInTheDocument();
  });
});
