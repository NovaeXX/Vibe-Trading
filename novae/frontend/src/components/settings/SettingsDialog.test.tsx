import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CONNECTION_STORAGE_KEY } from "../../lib/connectionSettings";
import { SettingsDialog } from "./SettingsDialog";

describe("SettingsDialog", () => {
  beforeEach(() => window.localStorage.clear());

  it("shows one credential field with visibility control and collapsed advanced options", async () => {
    const user = userEvent.setup();
    const connect = vi.fn().mockResolvedValue({
      authorized: true,
      expires_at: "2026-07-14T12:00:00+08:00",
      scope: "member",
      personal_api_enabled: true,
    });
    render(
      <SettingsDialog
        open
        onClose={vi.fn()}
        readStatus={vi.fn().mockResolvedValue({
          authorized: false,
          expires_at: null,
          scope: null,
          personal_api_enabled: true,
        })}
        connect={connect}
        deleteSession={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const input = await screen.findByLabelText("授权码或 API 密钥");
    expect(input).toHaveAttribute("type", "password");
    expect(screen.queryByText(/mfm|202607/i)).not.toBeInTheDocument();
    expect(screen.getByText("高级选项").closest("details")).not.toHaveAttribute("open");

    await user.click(screen.getByRole("button", { name: "显示凭据" }));
    expect(input).toHaveAttribute("type", "text");
    await user.click(screen.getByText("高级选项"));
    expect(screen.getByText("高级选项").closest("details")).toHaveAttribute("open");
    expect(screen.getByLabelText("服务商")).toBeInTheDocument();

    await user.type(input, "personal-key");
    await user.click(screen.getByRole("button", { name: "连接" }));

    expect(connect).toHaveBeenCalledWith(expect.objectContaining({ credential: "personal-key" }));
    expect(window.localStorage.getItem(CONNECTION_STORAGE_KEY)).toContain("personal-key");
  });

  it("never stores an owner authorization credential or a failed connection", async () => {
    const user = userEvent.setup();
    const readStatus = vi.fn().mockResolvedValue({
      authorized: false,
      expires_at: null,
      scope: null,
      personal_api_enabled: true,
    });
    const { rerender } = render(
      <SettingsDialog
        open
        onClose={vi.fn()}
        readStatus={readStatus}
        connect={vi.fn().mockResolvedValue({
          authorized: true,
          expires_at: null,
          scope: "owner",
          personal_api_enabled: true,
        })}
      />,
    );
    const input = await screen.findByLabelText("授权码或 API 密钥");
    await user.type(input, "owner-credential");
    await user.click(screen.getByRole("button", { name: "连接" }));
    expect(window.localStorage.getItem(CONNECTION_STORAGE_KEY)).toBeNull();

    rerender(
      <SettingsDialog
        open
        onClose={vi.fn()}
        readStatus={readStatus}
        connect={vi.fn().mockRejectedValue(new Error("rejected"))}
      />,
    );
    const failedInput = await screen.findByLabelText("授权码或 API 密钥");
    await user.type(failedInput, "failed-credential");
    await user.click(screen.getByRole("button", { name: "连接" }));
    expect(window.localStorage.getItem(CONNECTION_STORAGE_KEY)).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("连接失败");
  });

  it("keeps a successful member connection when browser storage is unavailable", async () => {
    const user = userEvent.setup();
    const storageFailure = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    render(
      <SettingsDialog
        open
        onClose={vi.fn()}
        readStatus={vi.fn().mockResolvedValue({
          authorized: false,
          expires_at: null,
          scope: null,
          personal_api_enabled: true,
        })}
        connect={vi.fn().mockResolvedValue({
          authorized: true,
          expires_at: null,
          scope: "member",
          personal_api_enabled: true,
        })}
      />,
    );

    const input = await screen.findByLabelText("授权码或 API 密钥");
    await user.type(input, "personal-key");
    await user.click(screen.getByRole("button", { name: "连接" }));

    expect(await screen.findByText(/已连接，待同步操作/)).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(screen.getByText("当前浏览器无法保存连接设置，下次连接时需要重新输入。"))
      .toBeInTheDocument();
    expect(screen.queryByText("personal-key")).not.toBeInTheDocument();
    storageFailure.mockRestore();
  });
});
