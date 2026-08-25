import { useCallback, useEffect, useState } from "react";

export const workspaceIds = [
  "overview",
  "radar",
  "quant",
  "potential",
  "watchlist",
  "daily",
] as const;

export type WorkspaceId = (typeof workspaceIds)[number];

function currentSearch(): string {
  return typeof window === "undefined" ? "" : window.location.search;
}

export function isWorkspaceId(value: string | null): value is WorkspaceId {
  return workspaceIds.includes(value as WorkspaceId);
}

export function readWorkspace(search = currentSearch()): WorkspaceId {
  const value = new URLSearchParams(search).get("view");
  return isWorkspaceId(value) ? value : "overview";
}

function writeWorkspace(workspace: WorkspaceId, mode: "push" | "replace") {
  const url = new URL(window.location.href);
  url.searchParams.set("view", workspace);
  window.history[`${mode}State`]({ workspace }, "", url);
}

export function pushWorkspace(workspace: WorkspaceId): void {
  writeWorkspace(workspace, "push");
}

export function useWorkspaceHistory(defaultWorkspace: WorkspaceId = "overview") {
  const [workspace, setWorkspace] = useState<WorkspaceId>(() =>
    isWorkspaceId(new URLSearchParams(currentSearch()).get("view"))
      ? readWorkspace()
      : defaultWorkspace,
  );

  useEffect(() => {
    const syncFromLocation = () => {
      const locationWorkspace = new URLSearchParams(currentSearch()).get("view");
      const nextWorkspace = isWorkspaceId(locationWorkspace)
        ? locationWorkspace
        : defaultWorkspace;
      setWorkspace(nextWorkspace);
      if (!isWorkspaceId(locationWorkspace)) {
        writeWorkspace(nextWorkspace, "replace");
      }
    };

    syncFromLocation();
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, [defaultWorkspace]);

  const navigate = useCallback(
    (nextWorkspace: WorkspaceId) => {
      const locationWorkspace = new URLSearchParams(currentSearch()).get("view");
      if (workspace === nextWorkspace && locationWorkspace === nextWorkspace) return;
      if (workspace === nextWorkspace) {
        writeWorkspace(nextWorkspace, "replace");
      } else {
        pushWorkspace(nextWorkspace);
      }
      setWorkspace(nextWorkspace);
    },
    [workspace],
  );

  return { workspace, navigate };
}
