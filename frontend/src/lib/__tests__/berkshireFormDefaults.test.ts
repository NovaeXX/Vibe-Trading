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

  it("uses the last submitted industry research focus from browser storage", () => {
    rememberBerkshireVariableValues("industry-research", {
      industry: "创新药",
      market: "A股",
      focus: "供需格局和龙头公司",
    });

    expect(defaultBerkshireVariableValue("industry-research", "focus")).toBe("供需格局和龙头公司");
  });

  it("does not remember blank industry research focus values", () => {
    rememberBerkshireVariableValues("industry-research", { focus: "   " });

    expect(defaultBerkshireVariableValue("industry-research", "focus")).toBe("");
  });
});
