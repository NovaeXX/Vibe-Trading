import { describe, expect, it } from "vitest";

import { entryActionForState, entryDetailStateLabels, entryStateLabels } from "./ranking";

describe("ranking entry actions", () => {
  it("maps detailed backend timing states to four user decisions", () => {
    expect(entryActionForState("ready")).toBe("ready");
    expect(entryActionForState("near_entry")).toBe("waiting");
    expect(entryActionForState("wait_pullback")).toBe("waiting");
    expect(entryActionForState("wait_confirmation")).toBe("waiting");
    expect(entryActionForState("not_participating")).toBe("avoid");
    expect(entryActionForState("do_not_chase")).toBe("avoid");
    expect(entryActionForState("blocked")).toBe("blocked");
    expect(entryActionForState("insufficient_data")).toBeNull();
  });

  it("uses concise decision labels without exposing technical errors as advice", () => {
    expect(entryStateLabels.ready).toBe("可入场");
    expect(entryStateLabels.wait_pullback).toBe("等待机会");
    expect(entryStateLabels.do_not_chase).toBe("暂不参与");
    expect(entryStateLabels.blocked).toBe("风险回避");
    expect(entryStateLabels.insufficient_data).toBe("行情待更新");
    expect(entryDetailStateLabels.ready).toBe("入场信号已确认");
    expect(entryDetailStateLabels.do_not_chase).toBe("不可追价");
  });
});