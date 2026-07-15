import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { NovaeScoutLoader } from "./NovaeScoutLoader";

describe("NovaeScoutLoader", () => {
  it("presents a branded loading state without changing its accessible label", () => {
    render(<NovaeScoutLoader label="正在加载全球市场数据" animated={false} />);

    const loader = screen.getByRole("status", { name: "正在加载全球市场数据" });
    expect(loader).toHaveClass("novae-scout-loader");
    expect(loader).toHaveAttribute("data-animated", "false");
    expect(screen.getByText("NOVAE 正在巡视数据")).toBeInTheDocument();
  });
});
