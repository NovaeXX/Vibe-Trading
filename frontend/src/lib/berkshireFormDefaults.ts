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
  const remembered = readHistory()[featureId]?.[variableName];
  if (remembered) return remembered;

  if (featureId === "industry-research" && variableName === "market") {
    return "A股";
  }
  return "";
}

export function rememberBerkshireVariableValues(featureId: string, values: Record<string, string>): void {
  const nextValues = Object.fromEntries(
    Object.entries(values)
      .map(([key, value]) => [key, value.trim()] as const)
      .filter(([, value]) => Boolean(value)),
  );
  if (Object.keys(nextValues).length === 0) return;

  const history = readHistory();
  history[featureId] = {
    ...(history[featureId] || {}),
    ...nextValues,
  };
  writeHistory(history);
}
