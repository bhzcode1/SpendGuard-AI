import { useState, type FormEvent } from "react";
import { ArrowLeft, CheckCircle2, ShieldCheck } from "lucide-react";
import { api, setStoredTokens } from "../api";
import type { User } from "../types";

export function AuthView({
  onAuth,
  initialMode = "login",
  onBack,
}: {
  onAuth: (user: User) => void;
  initialMode?: "login" | "register";
  onBack?: () => void;
}) {
  const [mode, setMode] = useState<"login" | "register">(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const resp =
        mode === "register"
          ? await api.register({ email, password, full_name: fullName, default_currency: currency })
          : await api.login({ email, password });
      setStoredTokens(resp.access_token, resp.refresh_token);
      onAuth(resp.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-brand-panel">
        <div className="auth-brand-logo">
          <div className="brand-mark">
            <ShieldCheck size={20} />
          </div>
          <span>SpendGuard AI</span>
        </div>

        <div className="auth-pitch">
          <h1>Every receipt, warranty, and repair — verified and searchable.</h1>
          <p>
            Turn physical bills, GST tax invoices, PDFs, and email receipts into an offline-first
            personal ownership vault with zero fabricated fields.
          </p>
          <div className="auth-feature-list">
            <div className="auth-feature-item">
              <CheckCircle2 size={16} color="#b98a55" />
              <span>Indian GSTIN mod-36 validation &amp; CGST/SGST/IGST breakdown</span>
            </div>
            <div className="auth-feature-item">
              <CheckCircle2 size={16} color="#b98a55" />
              <span>Product lifecycle timelines, repair ledgers &amp; claim packets</span>
            </div>
            <div className="auth-feature-item">
              <CheckCircle2 size={16} color="#b98a55" />
              <span>SQL-first purchase intelligence — instant answers, zero hallucinations</span>
            </div>
            <div className="auth-feature-item">
              <CheckCircle2 size={16} color="#b98a55" />
              <span>Offline-first sync with explicit conflict resolution</span>
            </div>
          </div>
        </div>

        <div style={{ fontSize: 12, color: "#b5a594" }}>
          Private by design · Original invoices encrypted &amp; tenant-isolated
        </div>
      </div>

      <div className="auth-form-panel">
        <div className="auth-card">
          {onBack && (
            <button
              id="auth-back-home"
              type="button"
              onClick={onBack}
              className="auth-back-link"
            >
              <ArrowLeft size={14} /> Back to SpendGuard AI
            </button>
          )}
          <h2>{mode === "login" ? "Sign in to SpendGuard" : "Create your account"}</h2>
          <p className="auth-subtitle">
            {mode === "login"
              ? "Access your purchase vault, warranties, and analytics."
              : "Start organizing receipts with private, zero-cost local AI extraction."}
          </p>

          {error && <div className="alert-banner error">{error}</div>}

          <form onSubmit={submit}>
            {mode === "register" && (
              <div className="field">
                <label htmlFor="auth-name">Full name</label>
                <input
                  id="auth-name"
                  className="input"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Aarav Mehta"
                  required
                />
              </div>
            )}

            <div className="field">
              <label htmlFor="auth-email">Email address</label>
              <input
                id="auth-email"
                className="input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                autoComplete="email"
                required
              />
            </div>

            <div className="field">
              <label htmlFor="auth-password">Password</label>
              <input
                id="auth-password"
                className="input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "register" ? "Minimum 8 characters" : "••••••••"}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 8 : 1}
                required
              />
            </div>

            {mode === "register" && (
              <div className="field">
                <label htmlFor="auth-currency">Default currency</label>
                <select
                  id="auth-currency"
                  className="select"
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value)}
                >
                  <option value="INR">INR (₹) — Indian Rupee</option>
                  <option value="USD">USD ($) — US Dollar</option>
                  <option value="EUR">EUR (€) — Euro</option>
                  <option value="GBP">GBP (£) — British Pound</option>
                </select>
              </div>
            )}

            <button id="auth-submit" type="submit" className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Please wait..." : mode === "login" ? "Sign in" : "Create account"}
            </button>
          </form>

          <div className="auth-switch">
            {mode === "login" ? (
              <>
                New to SpendGuard AI?{" "}
                <button type="button" onClick={() => { setMode("register"); setError(null); }}>
                  Create an account
                </button>
              </>
            ) : (
              <>
                Already have an account?{" "}
                <button type="button" onClick={() => { setMode("login"); setError(null); }}>
                  Sign in
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
