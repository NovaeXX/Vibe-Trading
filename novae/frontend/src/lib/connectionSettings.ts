export const CONNECTION_STORAGE_KEY = "novae:connection:v1";

export interface ConnectionSettings {
  provider: string;
  model: string;
  baseUrl: string;
  apiKey: string;
}

export function loadConnectionSettings(): ConnectionSettings | null {
  try {
    const value = window.localStorage.getItem(CONNECTION_STORAGE_KEY);
    if (!value) return null;
    const parsed = JSON.parse(value) as Partial<ConnectionSettings>;
    if (
      typeof parsed.provider !== "string"
      || typeof parsed.model !== "string"
      || typeof parsed.baseUrl !== "string"
      || typeof parsed.apiKey !== "string"
    ) {
      return null;
    }
    return parsed as ConnectionSettings;
  } catch {
    return null;
  }
}

export function saveConnectionSettings(settings: ConnectionSettings): boolean {
  try {
    window.localStorage.setItem(CONNECTION_STORAGE_KEY, JSON.stringify(settings));
    return true;
  } catch {
    return false;
  }
}

export function clearConnectionSettings(): void {
  try {
    window.localStorage.removeItem(CONNECTION_STORAGE_KEY);
  } catch {
    // The in-memory connection can still be cleared when browser storage is blocked.
  }
}
