import { useEffect, useState, type FormEvent } from "react";
import { Cpu, Download, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { api, clearStoredTokens } from "../api";
import { offlineStore } from "../offline";
import type { AIStatus, AuditLogEntry, SyncConflict, User } from "../types";

export function SettingsView({
  user,
  conflicts,
  onUserUpdated,
  onLoggedOut,
  onSyncNow,
  onNotify,
}: {
  user: User;
  conflicts: SyncConflict[];
  onUserUpdated: (u: User) => void;
  onLoggedOut: () => void;
  onSyncNow: () => void;
  onNotify: (msg: string) => void;
}) {
  const [fullName, setFullName] = useState(user.full_name);
  const [currency, setCurrency] = useState(user.default_currency);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [aiStatus, setAiStatus] = useState<AIStatus | null>(null);
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.auditLogs().then(setAuditLogs).catch(() => {});
    api.aiStatus().then(setAiStatus).catch(() => {});
  }, []);

  async function saveProfile(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const u = await api.updateMe({ full_name: fullName, default_currency: currency });
      onUserUpdated(u);
      onNotify("Profile preferences updated.");
    } finally {
      setBusy(false);
    }
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault();
    try {
      await api.changePassword(curPw, newPw);
      setCurPw("");
      setNewPw("");
      onNotify("Password changed. Other sessions have been revoked.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Password change failed");
    }
  }

  async function exportAll() {
    const data = await api.exportData();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "spendguard-personal-data-export.json";
    a.click();
    URL.revokeObjectURL(url);
    onNotify("Personal data exported.");
  }

  async function clearOfflineCache() {
    await offlineStore.clearAll();
    onNotify("Local IndexedDB cache cleared.");
  }

  async function resolve(id: string, resolution: "keep_server" | "keep_client") {
    await api.resolveConflict(id, resolution);
    onSyncNow();
    onNotify(`Conflict resolved (${resolution.replace("_", " ")}).`);
  }

  async function deleteAccount() {
    if (!confirm("Permanently delete your account, all invoices, stored files, and product history? This cannot be undone.")) return;
    await api.deleteAccount();
    await offlineStore.clearAll();
    clearStoredTokens();
    onLoggedOut();
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Settings, Sync &amp; Privacy</h1>
          <p>Manage your account, security, offline storage, sync conflicts, audit logs, and personal data.</p>
        </div>
      </div>

      {conflicts.length > 0 && (
        <div className="card" style={{ borderColor: "var(--amber)" }}>
          <div className="card-header">
            <span className="card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <ShieldAlert size={16} color="var(--amber)" /> Sync Conflicts Requiring Review ({conflicts.length})
            </span>
          </div>
          <div className="stack" style={{ gap: 12 }}>
            {conflicts.map((c) => (
              <div key={c.id} style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 14 }}>
                <div style={{ fontWeight: 600, marginBottom: 8 }}>
                  {c.entity_type} · base v{c.base_version} vs server v{c.server_version}
                </div>
                <div className="grid-2" style={{ fontSize: 12 }}>
                  <pre style={{ background: "var(--bg-subtle)", padding: 10, borderRadius: 6, margin: 0, overflow: "auto" }}>
                    <strong>Your offline edit:</strong>{"\n"}{JSON.stringify(c.client_payload, null, 2)}
                  </pre>
                  <pre style={{ background: "var(--bg-subtle)", padding: 10, borderRadius: 6, margin: 0, overflow: "auto" }}>
                    <strong>Server version:</strong>{"\n"}{JSON.stringify(c.server_snapshot, null, 2)}
                  </pre>
                </div>
                <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 10 }}>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => resolve(c.id, "keep_server")}>Keep server</button>
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => resolve(c.id, "keep_client")}>Apply offline edit</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid-2">
        <div className="card">
          <div className="card-header"><span className="card-title">Profile &amp; Currency</span></div>
          <form onSubmit={saveProfile}>
            <div className="field"><label>Full name</label><input className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} required /></div>
            <div className="field"><label>Email</label><input className="input" value={user.email} disabled /></div>
            <div className="field">
              <label>Default currency</label>
              <select className="select" value={currency} onChange={(e) => setCurrency(e.target.value)}>
                <option value="INR">INR (₹)</option>
                <option value="USD">USD ($)</option>
                <option value="EUR">EUR (€)</option>
                <option value="GBP">GBP (£)</option>
              </select>
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>Save preferences</button>
          </form>
        </div>

        <div className="card">
          <div className="card-header"><span className="card-title">Change Password</span></div>
          <form onSubmit={changePassword}>
            <div className="field"><label>Current password</label><input className="input" type="password" value={curPw} onChange={(e) => setCurPw(e.target.value)} required /></div>
            <div className="field"><label>New password (min 8 chars)</label><input className="input" type="password" minLength={8} value={newPw} onChange={(e) => setNewPw(e.target.value)} required /></div>
            <button type="submit" className="btn btn-secondary">Update password</button>
          </form>
        </div>
      </div>

      {aiStatus && (
        <div className="card">
          <div className="card-header">
            <span className="card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Cpu size={16} color="var(--primary)" /> AI &amp; Local Ollama Engine Status
            </span>
            <span className={`badge ${aiStatus.tier2_provider.reachable ? "badge-green" : "badge-neutral"}`}>
              Tier 0 Ready · Tier 2: {aiStatus.tier2_provider.provider}
            </span>
          </div>
          <p className="card-sub" style={{ marginBottom: 8 }}>{aiStatus.tier2_provider.detail}</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 16, fontSize: 12.5 }}>
            <div><span className="card-sub">Escalation threshold:</span> <strong>{Math.round(aiStatus.tier2_escalation_threshold * 100)}%</strong></div>
            <div><span className="card-sub">Configured model:</span> <strong className="mono">{aiStatus.tier2_provider.model || "none"}</strong></div>
            {aiStatus.tier2_provider.available_models.length > 0 && (
              <div><span className="card-sub">Local models:</span> <span className="mono">{aiStatus.tier2_provider.available_models.join(", ")}</span></div>
            )}
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-header"><span className="card-title">Data Portability, Offline Storage &amp; Erasure</span></div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          <button type="button" className="btn btn-secondary" onClick={exportAll}><Download size={14} /> Export JSON data</button>
          <button type="button" className="btn btn-secondary" onClick={() => api.downloadCsv()}><Download size={14} /> Export Receipts CSV</button>
          <button type="button" className="btn btn-secondary" onClick={onSyncNow}><RefreshCw size={14} /> Sync now</button>
          <button type="button" className="btn btn-secondary" onClick={clearOfflineCache}>Clear offline cache</button>
          <button type="button" className="btn btn-danger" onClick={deleteAccount}><Trash2 size={14} /> Delete account permanently</button>
        </div>
      </div>

      <div className="card">
        <div className="card-header"><span className="card-title">Security Audit Log</span></div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>Time</th><th>Action</th><th>Entity</th><th>IP</th></tr>
            </thead>
            <tbody>
              {auditLogs.map((a) => (
                <tr key={a.id} style={{ cursor: "default" }}>
                  <td className="mono" style={{ fontSize: 12 }}>{new Date(a.created_at).toLocaleString()}</td>
                  <td><span className="badge badge-neutral mono">{a.action}</span></td>
                  <td className="mono" style={{ fontSize: 12 }}>{a.entity_type || "—"}</td>
                  <td className="mono" style={{ fontSize: 12 }}>{a.ip_address || "—"}</td>
                </tr>
              ))}
              {auditLogs.length === 0 && (
                <tr><td colSpan={4} className="card-sub">No audit events recorded yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
