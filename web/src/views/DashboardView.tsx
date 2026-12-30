import { useEffect, useState } from "react";
import {
  Activity,
  Camera,
  Clock,
  Cpu,
  Download,
  FileText,
  Package,
  Search,
  ShieldCheck,
  Sparkles,
  Upload,
} from "lucide-react";
import { api, daysUntil, formatMoney } from "../api";
import { HorizontalBreakdown, MonthlySpendChart, RadialGauge } from "../components/Charts";
import type { AIStatus, AnalyticsData, Product, ReceiptSummary, User } from "../types";
import "./DashboardView.css";

const QUICK_PROMPTS = [
  "How much GST did I pay?",
  "Top merchants",
  "How much did I spend on repairs?",
  "Which warranties expire soon?",
];

export function DashboardView({
  user,
  currency,
  online,
  queuedCount,
  analytics,
  receipts,
  products,
  expiringWarranties,
  upcomingReturns,
  quickAsk,
  onQuickAskChange,
  onSubmitQuickAsk,
  onNavigate,
  onOpenReceipt,
  onExportCsv,
  onFilterReview,
}: {
  user: User;
  currency: string;
  online: boolean;
  queuedCount: number;
  analytics: AnalyticsData | null;
  receipts: ReceiptSummary[];
  products: Product[];
  expiringWarranties: ReceiptSummary[];
  upcomingReturns: ReceiptSummary[];
  quickAsk: string;
  onQuickAskChange: (v: string) => void;
  onSubmitQuickAsk: (q: string) => void;
  onNavigate: (
    target: "upload" | "receipts" | "products" | "warranties" | "intelligence" | "settings"
  ) => void;
  onOpenReceipt: (id: string) => void;
  onExportCsv: () => void;
  onFilterReview: () => void;
}) {
  const [aiStatus, setAiStatus] = useState<AIStatus | null>(null);

  useEffect(() => {
    if (!online) return;
    let active = true;
    api
      .aiStatus()
      .then((res) => {
        if (active) setAiStatus(res);
      })
      .catch(() => {
        // Silent fallback: keep analytics efficiency stats visible
      });
    return () => {
      active = false;
    };
  }, [online]);

  const greeting =
    new Date().getHours() < 12 ? "morning" : new Date().getHours() < 18 ? "afternoon" : "evening";
  const firstName = (user.full_name || user.email).split(" ")[0];

  const totalReceipts = analytics?.summary.total_receipts ?? receipts.length;
  const readyCount = receipts.filter((r) => r.status === "ready" && !r.is_duplicate).length;
  const nonDupCount = Math.max(receipts.filter((r) => !r.is_duplicate).length, 1);
  const readyPct = totalReceipts > 0 ? Math.min(100, (readyCount / nonDupCount) * 100) : 0;

  const cgst = analytics?.summary.cgst_total ?? 0;
  const sgst = analytics?.summary.sgst_total ?? 0;
  const igst = analytics?.summary.igst_total ?? 0;
  const gstSum = Math.max(cgst + sgst + igst, 1);
  const cgstPct = (cgst / gstSum) * 100;
  const sgstPct = (sgst / gstSum) * 100;
  const igstPct = (igst / gstSum) * 100;

  const activeWarranties = analytics?.summary.active_warranties ?? expiringWarranties.length;
  const expiring30 = analytics?.summary.expiring_warranties_30d ?? 0;
  const safeWarrantyPct =
    activeWarranties > 0 ? Math.max(0, ((activeWarranties - expiring30) / activeWarranties) * 100) : 100;

  const reviewCount = analytics?.summary.needs_review_count ?? receipts.filter((r) => r.needs_review).length;
  const dupCount = analytics?.summary.duplicate_count ?? receipts.filter((r) => r.is_duplicate).length;
  const cleanRatio = totalReceipts > 0 ? Math.max(0, ((totalReceipts - reviewCount - dupCount) / totalReceipts) * 100) : 100;

  const trend = analytics?.monthly_trend || [];
  const trendTotal = trend.reduce((s, d) => s + d.amount, 0);
  const trendPeak = trend.reduce((m, d) => Math.max(m, d.amount), 0);
  const trendAvg = trend.length ? trendTotal / trend.length : 0;

  const tier0Pct = Math.round((analytics?.ai_efficiency.tier0_only_ratio ?? 1) * 100);
  const avgMs = analytics?.ai_efficiency.avg_processing_ms ?? 0;
  const totalTokens = analytics?.ai_efficiency.total_llm_tokens ?? 0;
  const llmCost = analytics?.ai_efficiency.total_llm_cost_usd ?? 0;

  const tier2Online = Boolean(aiStatus?.tier2_provider.configured && aiStatus?.tier2_provider.reachable);
  const tier2Label = aiStatus?.tier2_provider.configured
    ? `${aiStatus.tier2_provider.provider}${aiStatus.tier2_provider.model ? ` · ${aiStatus.tier2_provider.model}` : ""}`
    : "Tier 0 Only";

  const segments = 12;
  const litSegments = Math.round((tier0Pct / 100) * segments);

  return (
    <div className="sg-dash">
      {/* Espresso Cockpit Hero Header */}
      <section className="sg-hero-band" aria-label="Vault overview header">
        <div className="sg-hero-top">
          <div>
            <div className="sg-hero-eyebrow">
              <span className="sg-live-pill">
                <span className={`sg-live-dot ${online ? "" : "warn"}`} />
                {online ? (queuedCount ? `Online · ${queuedCount} queued` : "Vault Live") : "Offline Cache"}
              </span>
              <span className="sg-meta-pill">
                <ShieldCheck size={11} /> {products.length} Product{products.length === 1 ? "" : "s"} Tracked
              </span>
              <span className="sg-meta-pill">
                <Cpu size={11} /> {tier2Online ? tier2Label : "Tier 0 Local Rules"}
              </span>
            </div>
            <h1>Good {greeting}, {firstName}</h1>
            <p className="sg-hero-sub">
              Personal purchase intelligence, GST verification, warranty deadlines, and extraction telemetry.
            </p>
          </div>
          <div className="sg-hero-actions">
            <button type="button" className="btn sg-btn-outline-cream" onClick={() => onNavigate("intelligence")}>
              <Sparkles size={15} /> Ask AI
            </button>
            <button type="button" className="btn sg-btn-cream" onClick={() => onNavigate("upload")}>
              <Upload size={15} /> Upload Receipt
            </button>
          </div>
        </div>

        <div className="sg-quick-strip">
          <button type="button" className="sg-quick-tile" onClick={() => onNavigate("upload")}>
            <span className="sg-quick-icon"><Camera size={15} /></span>
            <span>
              <span className="sg-quick-label">Scan or Take Photo</span>
              <span className="sg-quick-hint">JPG, PNG, PDF, EML</span>
            </span>
          </button>
          <button type="button" className="sg-quick-tile" onClick={() => onNavigate("receipts")}>
            <span className="sg-quick-icon"><FileText size={15} /></span>
            <span>
              <span className="sg-quick-label">Browse Vault</span>
              <span className="sg-quick-hint">{totalReceipts} invoices stored</span>
            </span>
          </button>
          <button type="button" className="sg-quick-tile" onClick={() => onNavigate("warranties")}>
            <span className="sg-quick-icon"><Clock size={15} /></span>
            <span>
              <span className="sg-quick-label">Warranties &amp; Returns</span>
              <span className="sg-quick-hint">{activeWarranties} active · {upcomingReturns.length} returns</span>
            </span>
          </button>
          <button type="button" className="sg-quick-tile" onClick={onExportCsv}>
            <span className="sg-quick-icon"><Download size={15} /></span>
            <span>
              <span className="sg-quick-label">Export CSV</span>
              <span className="sg-quick-hint">Formula-safe ledger</span>
            </span>
          </button>
        </div>
      </section>

      {/* 4-Column Bento Telemetry KPI Grid */}
      <section className="sg-kpi-grid" aria-label="Key vault metrics">
        <button type="button" className="sg-kpi" onClick={() => onNavigate("receipts")}>
          <div className="sg-kpi-head">
            <span className="sg-kpi-kicker">Total Vault Spend</span>
            <span className="badge badge-muted mono" style={{ fontSize: 10 }}>{totalReceipts} bills</span>
          </div>
          <div className="sg-kpi-body">
            <div>
              <div className="sg-kpi-num">{formatMoney(analytics?.summary.total_spend ?? 0, currency)}</div>
              <div className="sg-kpi-sub">{readyCount} extracted · {dupCount} dup excluded</div>
            </div>
            <RadialGauge percent={readyPct} size={50} color="var(--primary)" label="Extraction readiness" />
          </div>
        </button>

        <button type="button" className="sg-kpi" onClick={() => onNavigate("intelligence")}>
          <div className="sg-kpi-head">
            <span className="sg-kpi-kicker">GST &amp; Tax Recorded</span>
            <span className="badge badge-muted mono" style={{ fontSize: 10 }}>Mod-36</span>
          </div>
          <div>
            <div className="sg-kpi-num">{formatMoney(analytics?.summary.total_tax ?? 0, currency)}</div>
            <div className="sg-stack-bar" style={{ marginTop: 10 }} aria-hidden="true">
              {cgst > 0 && <div style={{ width: `${cgstPct}%`, background: "#7b3237" }} />}
              {sgst > 0 && <div style={{ width: `${sgstPct}%`, background: "#b98a55" }} />}
              {igst > 0 && <div style={{ width: `${igstPct}%`, background: "#5a4f47" }} />}
            </div>
          </div>
          <div className="sg-gst-legend">
            <span><i className="sg-swatch" style={{ background: "#7b3237" }} />CGST {formatMoney(cgst, currency).replace(/\.00$/, "")}</span>
            <span><i className="sg-swatch" style={{ background: "#b98a55" }} />SGST {formatMoney(sgst, currency).replace(/\.00$/, "")}</span>
            <span><i className="sg-swatch" style={{ background: "#5a4f47" }} />IGST {formatMoney(igst, currency).replace(/\.00$/, "")}</span>
          </div>
        </button>

        <button type="button" className="sg-kpi" onClick={() => onNavigate("warranties")}>
          <div className="sg-kpi-head">
            <span className="sg-kpi-kicker">Warranty Shield</span>
            {upcomingReturns.length > 0 && (
              <span className="badge badge-amber mono" style={{ fontSize: 10 }}>{upcomingReturns.length} ret.</span>
            )}
          </div>
          <div className="sg-kpi-body">
            <div>
              <div className="sg-kpi-num">{activeWarranties}</div>
              <div className="sg-kpi-sub">{expiring30} expiring within 30d</div>
            </div>
            <RadialGauge
              percent={safeWarrantyPct}
              size={50}
              color={expiring30 > 0 ? "var(--amber)" : "var(--accent)"}
              label="Warranty health"
            />
          </div>
        </button>

        <button type="button" className="sg-kpi" onClick={onFilterReview}>
          <div className="sg-kpi-head">
            <span className="sg-kpi-kicker">Vault Integrity</span>
            <span className={`badge ${reviewCount > 0 || dupCount > 0 ? "badge-amber" : "badge-green"} mono`} style={{ fontSize: 10 }}>
              {reviewCount > 0 ? "Review" : "Clean"}
            </span>
          </div>
          <div className="sg-kpi-body">
            <div>
              <div className="sg-kpi-num">{reviewCount}</div>
              <div className="sg-kpi-sub">{dupCount} duplicate{dupCount === 1 ? "" : "s"} flagged</div>
            </div>
            <RadialGauge
              percent={cleanRatio}
              size={50}
              color={cleanRatio < 75 ? "var(--amber)" : "var(--primary)"}
              label="Clean invoice ratio"
            />
          </div>
        </button>
      </section>

      {/* Command Query Bar + Instant Prompt Chips */}
      <form
        className="sg-ask-card"
        onSubmit={(e) => {
          e.preventDefault();
          if (quickAsk.trim()) onSubmitQuickAsk(quickAsk.trim());
        }}
      >
        <div className="sg-ask-row">
          <Search size={17} color="var(--text-muted)" />
          <input
            value={quickAsk}
            onChange={(e) => onQuickAskChange(e.target.value)}
            placeholder="Ask: “Where did I buy my laptop?” or “How much GST did I pay this year?”"
            aria-label="Ask SpendGuard natural language question"
          />
          <button type="submit" className="btn btn-primary btn-sm">
            <Sparkles size={13} /> Ask
          </button>
        </div>
        <div className="sg-prompt-chips">
          {QUICK_PROMPTS.map((q) => (
            <button key={q} type="button" className="sg-prompt-chip" onClick={() => onSubmitQuickAsk(q)}>
              {q}
            </button>
          ))}
        </div>
      </form>

      {/* Main Analytics Split: Trend Area+Bar + Cockpit AI Telemetry */}
      <section className="sg-main-split">
        <div className="card" style={{ borderRadius: 15 }}>
          <div className="card-header">
            <span className="card-title">Monthly Spending Trend</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onNavigate("intelligence")}>
              Full analytics →
            </button>
          </div>
          {trend.length > 0 && (
            <div className="sg-trend-stats">
              <div className="sg-stat-chip">
                <span>Window</span>
                <strong>{trend.length} mo</strong>
              </div>
              <div className="sg-stat-chip">
                <span>Peak</span>
                <strong>{formatMoney(Math.round(trendPeak), currency).replace(/\.00$/, "")}</strong>
              </div>
              <div className="sg-stat-chip">
                <span>Avg / mo</span>
                <strong>{formatMoney(Math.round(trendAvg), currency).replace(/\.00$/, "")}</strong>
              </div>
            </div>
          )}
          <MonthlySpendChart data={trend} currency={currency} />
        </div>

        {/* Cockpit Telemetry Panel */}
        <aside className="sg-telemetry-card" aria-label="AI and OCR engine telemetry">
          <div className="sg-tele-head">
            <span className="sg-tele-title">
              <Activity size={13} color="#e6be8a" /> AI &amp; OCR Monitor
            </span>
            <span className="sg-live-pill" style={{ padding: "2px 8px", fontSize: 10 }}>
              <span className={`sg-live-dot ${online ? "" : "warn"}`} />
              {online ? "READY" : "OFFLINE"}
            </span>
          </div>

          <div className="sg-tele-gauge-row">
            <RadialGauge
              percent={tier0Pct}
              size={56}
              strokeWidth={6}
              color="#b98a55"
              trackColor="rgba(239,230,216,0.14)"
              label="Tier 0 deterministic ratio"
            />
            <div>
              <div style={{ fontSize: 13.5, fontWeight: 500, color: "#efe6d8" }}>
                Zero-Token Resolution
              </div>
              <div style={{ fontSize: 11.5, color: "rgba(239,230,216,0.62)", marginTop: 2 }}>
                Invoices finished by Tier 0 deterministic rules without invoking an LLM.
              </div>
            </div>
          </div>

          <div className="sg-tele-meter">
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, fontFamily: "var(--font-mono)", color: "rgba(239,230,216,0.62)" }}>
              <span>TIER 0 EFFICIENCY</span>
              <span style={{ color: "#e6be8a" }}>{tier0Pct}%</span>
            </div>
            <div className="sg-tele-bar" aria-hidden="true">
              {Array.from({ length: segments }).map((_, i) => (
                <span
                  key={i}
                  className={`sg-tele-seg${i < litSegments ? (i >= 9 ? " primary" : " on") : ""}`}
                />
              ))}
            </div>
          </div>

          <div className="sg-tele-metrics">
            <div className="sg-tele-cell">
              <span>Avg Latency</span>
              <strong>{avgMs.toFixed(1)} ms</strong>
            </div>
            <div className="sg-tele-cell">
              <span>LLM Tokens</span>
              <strong>{totalTokens.toLocaleString()}</strong>
            </div>
            <div className="sg-tele-cell">
              <span>AI Cost</span>
              <strong>${llmCost.toFixed(2)}</strong>
            </div>
            <div className="sg-tele-cell">
              <span>OCR Engine</span>
              <strong>{aiStatus?.tier0_deterministic.ocr_enabled === false ? "Off" : "Tesseract 5"}</strong>
            </div>
          </div>

          <div className="sg-tele-foot">
            <span className="mono">{tier2Online ? tier2Label : "Local SQL + rules"}</span>
            <button type="button" onClick={() => onNavigate("settings")}>
              Configure →
            </button>
          </div>
        </aside>
      </section>

      {/* Lower Bento Trio: Categories | Top Merchants | Upcoming Deadlines */}
      <section className="sg-trio-grid">
        <div className="card" style={{ borderRadius: 15 }}>
          <div className="card-header">
            <span className="card-title">Spending by Category</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onNavigate("products")}>
              <Package size={13} /> Products
            </button>
          </div>
          <HorizontalBreakdown
            items={analytics?.by_category || []}
            currency={currency}
            labelKey="category"
            showShare
          />
        </div>

        <div className="card" style={{ borderRadius: 15 }}>
          <div className="card-header">
            <span className="card-title">Top Merchants</span>
            <span className="mono" style={{ fontSize: 10.5, color: "var(--text-muted)" }}>
              {(analytics?.by_merchant || []).length} sellers
            </span>
          </div>
          <HorizontalBreakdown
            items={(analytics?.by_merchant || []).map((m) => ({
              merchant: m.merchant,
              amount: m.amount,
              count: m.count,
            }))}
            currency={currency}
            labelKey="merchant"
            showShare
          />
        </div>

        <div className="card" style={{ borderRadius: 15 }}>
          <div className="card-header">
            <span className="card-title">Upcoming Deadlines</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => onNavigate("warranties")}>
              Manage →
            </button>
          </div>
          {expiringWarranties.length === 0 && upcomingReturns.length === 0 ? (
            <div className="empty-state" style={{ padding: "20px 10px" }}>
              <p>No upcoming warranty expirations or return deadlines documented.</p>
            </div>
          ) : (
            <div className="stack" style={{ gap: 8 }}>
              {upcomingReturns.slice(0, 3).map((r) => {
                const days = daysUntil(r.return_deadline);
                return (
                  <div key={`ret-${r.id}`} className="sg-deadline-item" onClick={() => onOpenReceipt(r.id)}>
                    <div style={{ display: "flex", alignItems: "center", gap: 9, minWidth: 0 }}>
                      <span className="sg-deadline-dot" style={{ background: "#b98a55" }} />
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 600, fontSize: 12.8, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                          {r.merchant_name || r.original_filename}
                        </div>
                        <div className="card-sub">Return: {r.return_deadline}</div>
                      </div>
                    </div>
                    <span className="badge badge-amber mono">{days}d</span>
                  </div>
                );
              })}
              {expiringWarranties.slice(0, 4).map((r) => {
                const days = daysUntil(r.warranty_expiry) ?? 99;
                return (
                  <div key={`war-${r.id}`} className="sg-deadline-item" onClick={() => onOpenReceipt(r.id)}>
                    <div style={{ display: "flex", alignItems: "center", gap: 9, minWidth: 0 }}>
                      <span
                        className="sg-deadline-dot"
                        style={{ background: days <= 30 ? "#9e2a2b" : "#7b3237" }}
                      />
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 600, fontSize: 12.8, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                          {r.merchant_name || r.original_filename}
                        </div>
                        <div className="card-sub">Warranty: {r.warranty_expiry}</div>
                      </div>
                    </div>
                    <span className={`badge mono ${days <= 30 ? "badge-amber" : "badge-green"}`}>
                      {days}d
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Recent Invoices Ledger */}
      <section className="card" style={{ borderRadius: 15 }}>
        <div className="card-header">
          <span className="card-title">Recent Invoices</span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onNavigate("receipts")}>
            View all ({receipts.length}) →
          </button>
        </div>
        {receipts.length === 0 ? (
          <div className="empty-state" style={{ padding: "24px 12px" }}>
            <p>No receipts yet. Upload a PDF, photo, or email invoice to get started.</p>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("upload")}>
              Upload first receipt
            </button>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Merchant / Invoice</th>
                  <th>Date</th>
                  <th>Category</th>
                  <th>Confidence</th>
                  <th>Status</th>
                  <th style={{ textAlign: "right" }}>Amount</th>
                </tr>
              </thead>
              <tbody>
                {receipts.slice(0, 6).map((r) => {
                  const confPct = r.overall_confidence ? Math.round(r.overall_confidence * 100) : null;
                  return (
                    <tr key={r.id} onClick={() => onOpenReceipt(r.id)}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{r.merchant_name || r.original_filename}</div>
                        <div className="card-sub mono" style={{ fontSize: 11 }}>
                          {r.invoice_number || r.original_filename}
                        </div>
                      </td>
                      <td className="mono" style={{ fontSize: 12 }}>{r.purchase_date || "Undated"}</td>
                      <td><span className="badge badge-muted">{r.category}</span></td>
                      <td>
                        {confPct !== null ? (
                          <span className="sg-conf-pill">
                            <span className="sg-conf-mini">
                              <span style={{ width: `${confPct}%` }} />
                            </span>
                            {confPct}%
                          </span>
                        ) : (
                          <span className="card-sub">—</span>
                        )}
                      </td>
                      <td>
                        {r.is_duplicate ? (
                          <span className="badge badge-amber">Duplicate</span>
                        ) : r.is_verified ? (
                          <span className="badge badge-green">Verified</span>
                        ) : r.needs_review ? (
                          <span className="badge badge-amber">Review</span>
                        ) : (
                          <span className="badge badge-muted">Ready</span>
                        )}
                      </td>
                      <td className="tabular mono" style={{ textAlign: "right", fontWeight: 600 }}>
                        {formatMoney(r.total_amount, r.currency)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
