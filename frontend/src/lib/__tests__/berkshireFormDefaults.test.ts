import { beforeEach, describe, expect, it } from "vitest";
import {
  defaultBerkshireVariableValue,
  rememberBerkshireVariableValues,
} from "../berkshireFormDefaults";

describe("berkshireFormDefaults", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("defaults industry research market to A股", () => {
    expect(defaultBerkshireVariableValue("industry-research", "market")).toBe("A股");
  });

  it("keeps other feature market fields blank by default", () => {
    expect(defaultBerkshireVariableValue("investment-research", "market")).toBe("");
  });

  it("uses the last submitted value for any Berkshire feature field", () => {
    rememberBerkshireVariableValues("investment-research", {
      target: "贵州茅台",
      market: "A股",
      focus: "长期竞争力和估值安全边际",
    });

    expect(defaultBerkshireVariableValue("investment-research", "target")).toBe("贵州茅台");
    expect(defaultBerkshireVariableValue("investment-research", "market")).toBe("A股");
    expect(defaultBerkshireVariableValue("investment-research", "focus")).toBe("长期竞争力和估值安全边际");
  });

  it("uses stored industry research market before falling back to A股", () => {
    rememberBerkshireVariableValues("industry-research", {
      industry: "创新药",
      market: "港股",
      focus: "供需格局和龙头公司",
    });

    expect(defaultBerkshireVariableValue("industry-research", "market")).toBe("港股");
    expect(defaultBerkshireVariableValue("industry-research", "focus")).toBe("供需格局和龙头公司");
  });

  it("does not let blank values overwrite remembered values", () => {
    rememberBerkshireVariableValues("industry-funnel", { market: "A股", theme: "机器人" });
    rememberBerkshireVariableValues("industry-funnel", { market: "   ", theme: "" });

    expect(defaultBerkshireVariableValue("industry-funnel", "market")).toBe("A股");
    expect(defaultBerkshireVariableValue("industry-funnel", "theme")).toBe("机器人");
  });
});
