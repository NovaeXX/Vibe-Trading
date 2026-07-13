import { CheckCircle2, LoaderCircle, LogOut, X } from "lucide-react";
import { useEffect, useState } from "react";

import {
  createAuthSession,
  deleteAuthSession,
  getAuthStatus,
  type AuthStatus,
} from "../../lib/api";
import { useWatchlist } from "../watchlist/WatchlistContext";

interface SettingsDialogProps {
  open: boolean;
  onClose: () => void;
  readStatus?: () => Promise<AuthStatus>;
  createSession?: (credential: string) => Promise<AuthStatus>;
  deleteSession?: () => Promise<void>;
}

export function SettingsDialog({
  open,
  onClose,
  readStatus = getAuthStatus,
  createSession = createAuthSession,
  deleteSession = deleteAuthSession,
}: SettingsDialogProps) {
  const watchlist = useWatchlist();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [credential, setCredential] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setError(null);
    void readStatus()
      .then((next) => {
        if (active) setStatus(next);
      })
      .catch(() => {
        if (active) setStatus({ authorized: false, expires_at: null });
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
    try {
      const next = await createSession(credential);
      setCredential("");
      setStatus(next);
      await watchlist.sync();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "授权失败");
    } finally {
      setLoading(false);
    }
  };

  const logout = async () => {
    setLoading(true);
    setError(null);
    try {
      await deleteSession();
      setStatus({ authorized: false, expires_at: null });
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
              <div><h3>自选股同步</h3><p>未授权时，自选股仍保存在当前浏览器。</p></div>
              <span data-state={status?.authorized ? "authorized" : "local"}>{status?.authorized ? "已授权" : "仅本机"}</span>
            </div>
            {status?.authorized ? (
              <div className="authorization-success">
                <CheckCircle2 aria-hidden="true" size={18} />
                <div><strong>已授权，当前浏览器会与服务器同步</strong><p>待同步操作：{watchlist.pendingCount} 项</p></div>
              </div>
            ) : (
              <form onSubmit={(event) => { event.preventDefault(); void authorize(); }}>
                <label htmlFor="owner-credential">授权码</label>
                <input
                  id="owner-credential"
                  type="password"
                  value={credential}
                  autoComplete="current-password"
                  placeholder="请输入管理员提供的授权码"
                  onChange={(event) => setCredential(event.target.value)}
                />
                <button className="primary-command" type="submit" disabled={loading || !credential.trim()}>
                  {loading ? <LoaderCircle aria-hidden="true" size={16} /> : null}
                  授权并同步
                </button>
              </form>
            )}
            {status?.authorized ? (
              <button className="secondary-command" type="button" disabled={loading} onClick={() => void logout()}><LogOut aria-hidden="true" size={15} />退出授权</button>
            ) : null}
            {error ? <p className="settings-error" role="alert">{error}</p> : null}
          </section>
        </div>
      </section>
    </div>
  );
}
