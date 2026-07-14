import { Eye, EyeOff, LoaderCircle, LogOut, X } from "lucide-react";
import { useEffect, useState } from "react";

import {
  connect as connectApi,
  deleteAuthSession,
  getAuthStatus,
  type AuthStatus,
  type ConnectRequest,
} from "../../lib/api";
import {
  clearConnectionSettings,
  loadConnectionSettings,
  saveConnectionSettings,
} from "../../lib/connectionSettings";
import { useWatchlist } from "../watchlist/WatchlistContext";

interface SettingsDialogProps {
  open: boolean;
  onClose: () => void;
  readStatus?: () => Promise<AuthStatus>;
  connect?: (request: ConnectRequest) => Promise<AuthStatus>;
  deleteSession?: () => Promise<void>;
}

export function SettingsDialog({
  open,
  onClose,
  readStatus = getAuthStatus,
  connect = connectApi,
  deleteSession = deleteAuthSession,
}: SettingsDialogProps) {
  const watchlist = useWatchlist();
  const storedSettings = loadConnectionSettings();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [credential, setCredential] = useState("");
  const [provider, setProvider] = useState(storedSettings?.provider ?? "openai");
  const [model, setModel] = useState(storedSettings?.model ?? "gpt-5-mini");
  const [baseUrl, setBaseUrl] = useState(storedSettings?.baseUrl ?? "https://api.openai.com/v1");
  const [showCredential, setShowCredential] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [storageNotice, setStorageNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setError(null);
    void readStatus()
      .then((next) => {
        if (active) setStatus(next);
      })
      .catch(() => {
        if (active) setStatus({
          authorized: false,
          expires_at: null,
          scope: null,
          personal_api_enabled: false,
        });
      });
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKey);
    return () => {
      active = false;
      document.removeEventListener("keydown", handleKey);
    };
  }, [onClose, open, readStatus]);

  if (!open) return null;

  const authorize = async () => {
    if (!credential.trim()) return;
    setLoading(true);
    setError(null);
    setStorageNotice(null);
    try {
      const submittedCredential = credential;
      const next = await connect({
        credential: submittedCredential,
        provider: provider.trim() || undefined,
        model: model.trim() || undefined,
        base_url: baseUrl.trim() || undefined,
      });
      setCredential("");
      if (next.scope === "member") {
        const persisted = saveConnectionSettings({
          provider: provider.trim(),
          model: model.trim(),
          baseUrl: baseUrl.trim(),
          apiKey: submittedCredential,
        });
        if (!persisted) {
          setStorageNotice("当前浏览器无法保存连接设置，下次连接时需要重新输入。");
        }
      } else if (next.scope === "owner") {
        clearConnectionSettings();
      }
      setStatus(next);
      await watchlist.sync();
    } catch {
      setError("连接失败，请检查凭据或连接设置后重试。");
    } finally {
      setLoading(false);
    }
  };

  const logout = async () => {
    setLoading(true);
    setError(null);
    try {
      await deleteSession();
      clearConnectionSettings();
      setStatus({
        authorized: false,
        expires_at: null,
        scope: null,
        personal_api_enabled: status?.personal_api_enabled ?? false,
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "退出授权失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="settings-dialog-layer">
      <button className="settings-backdrop" type="button" aria-label="关闭设置" onClick={onClose} />
      <section className="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title">
        <header>
          <div><p>NOVAE</p><h2 id="settings-title">设置</h2></div>
          <button className="icon-button" type="button" aria-label="关闭设置" title="关闭" onClick={onClose}><X aria-hidden="true" size={18} /></button>
        </header>
        <div className="settings-dialog-body">
          <section className="settings-section">
            <div className="settings-section-heading">
              <div><h3>连接设置</h3><p>{status?.personal_api_enabled ? "支持个人 API 密钥连接。" : "当前仅支持服务端授权连接。"}</p></div>
              <span data-state={status?.authorized ? "authorized" : "local"}>{status?.authorized ? "已连接" : "未连接"}</span>
            </div>
            <p className="settings-connection-status" aria-live="polite">{status?.authorized ? `已连接，待同步操作：${watchlist.pendingCount} 项` : "连接后可同步当前浏览器中的自选股。"}</p>
            <form onSubmit={(event) => { event.preventDefault(); void authorize(); }}>
              <label htmlFor="connection-credential">授权码或 API 密钥</label>
              <div className="settings-input-with-action">
                <input
                  id="connection-credential"
                  type={showCredential ? "text" : "password"}
                  value={credential}
                  autoComplete="current-password"
                  onChange={(event) => setCredential(event.target.value)}
                />
                <button
                  className="icon-button"
                  type="button"
                  aria-label={showCredential ? "隐藏凭据" : "显示凭据"}
                  title={showCredential ? "隐藏凭据" : "显示凭据"}
                  onClick={() => setShowCredential((visible) => !visible)}
                >
                  {showCredential ? <EyeOff aria-hidden="true" size={18} /> : <Eye aria-hidden="true" size={18} />}
                </button>
              </div>
              <details>
                <summary>高级选项</summary>
                <label htmlFor="connection-provider">服务商</label>
                <input id="connection-provider" value={provider} onChange={(event) => setProvider(event.target.value)} />
                <label htmlFor="connection-model">模型</label>
                <input id="connection-model" value={model} onChange={(event) => setModel(event.target.value)} />
                <label htmlFor="connection-base-url">基础地址</label>
                <input id="connection-base-url" type="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} />
              </details>
              <button className="primary-command" type="submit" disabled={loading || !credential.trim()}>
                {loading ? <LoaderCircle aria-hidden="true" size={16} /> : null}
                连接
              </button>
            </form>
            {status?.authorized ? (
              <button className="secondary-command" type="button" disabled={loading} onClick={() => void logout()}><LogOut aria-hidden="true" size={15} />退出授权</button>
            ) : null}
            {storageNotice ? <p className="settings-connection-notice" role="status">{storageNotice}</p> : null}
            {error ? <p className="settings-error" role="alert">{error}</p> : null}
          </section>
        </div>
      </section>
    </div>
  );
}
