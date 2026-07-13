import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SettingsDialog } from "./SettingsDialog";

describe("SettingsDialog", () => {
  it("uses a password field without revealing the authorization rule", async () => {
    const user = userEvent.setup();
    const createSession = vi.fn().mockResolvedValue({
      authorized: true,
      expires_at: "2026-07-14T12:00:00+08:00",
    });
    render(
      <SettingsDialog
        open
        onClose={vi.fn()}
        readStatus={vi.fn().mockResolvedValue({ authorized: false, expires_at: null })}
        createSession={createSession}
        deleteSession={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const input = await screen.findByLabelText("授权码");
    expect(input).toHaveAttribute("type", "password");
    expect(screen.queryByText(/mfm|202607/i)).not.toBeInTheDocument();

    await user.type(input, "owner-secret");
    await user.click(screen.getByRole("button", { name: "授权并同步" }));

    expect(createSession).toHaveBeenCalledWith("owner-secret");
    expect(await screen.findByText("已授权，当前浏览器会与服务器同步")).toBeInTheDocument();
  });
});
