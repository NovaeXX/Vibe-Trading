const HISTORY_KEY = "berkshire_form_history";

type FeatureHistory = Record<string, Record<string, string>>;

function browserStorage(): Storage | null {
  if (typeof window === "undefined") return null;
  return window.localStorage;
}

function readHistory(): FeatureHistory {
  const storage = browserStorage();
  if (!storage) return {};
  try {
    const parsed = JSON.parse(storage.getItem(HISTORY_KEY) || "{}") as FeatureHistory;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function writeHistory(history: FeatureHistory): void {
  const storage = browserStorage();
  if (!storage) return;
  storage.setItem(HISTORY_KEY, JSON.stringify(history));
}

export function defaultBerkshireVariableValue(featureId: string, variableName: string): string {
  if (featureId === "industry-research" && variableName === "market") {
    return "A股";
  }
  if (featureId === "industry-research" && variableName === "focus") {
    return readHistory()[featureId]?.focus || "";
  }
  return "";
}

export function rememberBerkshireVariableValues(featureId: string, values: Record<string, string>): void {
  if (featureId !== "industry-research") return;
  const focus = values.focus?.trim();
  if (!focus) return;
  const history = readHistory();
  history[featureId] = {
    ...(history[featureId] || {}),
    focus,
  };
  writeHistory(history);
}
