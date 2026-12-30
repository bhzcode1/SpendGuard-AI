import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bell,
  Clock,
  Download,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Package,
  Receipt as ReceiptIcon,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  Upload,
} from "lucide-react";
import { api, clearStoredTokens, daysUntil, formatMoney, tryRefresh } from "./api";
import { HorizontalBreakdown, MonthlySpendChart } from "./components/Charts";
import { ClerkBridge, ClerkUserMenu, type ClerkSessionState } from "./components/ClerkBridge";
import { offlineStore } from "./offline";
import type {
  AnalyticsData,
  AppNotification,
  Product,
  ReceiptSummary,
  SyncConflict,
  User,
} from "./types";
import { AuthView } from "./views/AuthView";
import { IntelligenceView } from "./views/IntelligenceView";
import { LandingView } from "./views/LandingView";
import { ProductsView } from "./views/ProductsView";
import { ReceiptDetailView } from "./views/ReceiptDetailView";
import { SettingsView } from "./views/SettingsView";
import { UploadView } from "./views/UploadView";

type Page =
  | "dashboard"
  | "upload"
  | "receipts"
  | "receipt_detail"
  | "products"
  | "warranties"
  | "intelligence"
  | "notifications"
  | "settings";

export default function App({ clerkEnabled = false }: { clerkEnabled?: boolean }) {
  const [user, setUser] = useState<User | null>(null);
  const [booting, setBooting] = useState(true);
  const [authScreen, setAuthScreen] = useState<"landing" | "login" | "register">("landing");
  const [clerkState, setClerkState] = useState<ClerkSessionState | null>(null);
  const [page, setPage] = useState<Page>("dashboard");
  const [selectedReceiptId, setSelectedReceiptId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [theme, setTheme] = useState<"light" | "dark">(
    () => (localStorage.getItem("sg_theme") as "light" | "dark") || "light"
  );
  const [online, setOnline] = useState(navigator.onLine);
  const [syncing, setSyncing] = useState(false);
  const [queuedCount, setQueuedCount] = useState(0);
  const [toast, setToast] = useState<string | null>(null);

  // Domain state
  const [receipts, setReceipts] = useState<ReceiptSummary[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);
  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const [conflicts, setConflicts] = useState<SyncConflict[]>([]);

  // Receipt filters
  const [searchQ, setSearchQ] = useState("");
  const [catFilter, setCatFilter] = useState("");
  const [reviewOnly, setReviewOnly] = useState(false);
  const [dupOnly, setDupOnly] = useState(false);
  const [gstOnly, setGstOnly] = useState(false);
  const [quickAsk, setQuickAsk] = useState("");

  const notify = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3400);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("sg_theme", theme);
  }, [theme]);

  const loadAll = useCallback(async () => {
    const qUploads = await offlineStore.getQueuedUploads();
    setQueuedCount(qUploads.length);
    if (!navigator.onLine) {
      const [cRecs, cProds] = await Promise.all([
        offlineStore.getCachedReceipts<ReceiptSummary>(),
        offlineStore.getCachedProducts<Product>(),
      ]);
      if (cRecs.length) setReceipts(cRecs);
      if (cProds.length) setProducts(cProds);
      return;
    }
    try {
      const [recRes, prodRes, anRes, nRes, cRes] = await Promise.all([
        api.listReceipts({ page_size: 100 }),
        api.listProducts(),
        api.analytics(12),
        api.notifications(),
        api.listConflicts(),
      ]);
      setReceipts(recRes.items);
      setProducts(prodRes);
      setAnalytics(anRes);
      setNotifications(nRes);
      setConflicts(cRes);
      await offlineStore.cacheReceipts(recRes.items);
      await offlineStore.cacheProducts(prodRes);
      await offlineStore.setLastSync(new Date().toISOString());
    } catch {
      // Fall back silently to cached offline data
      const cRecs = await offlineStore.getCachedReceipts<ReceiptSummary>();
      if (cRecs.length) setReceipts(cRecs);
    }
  }, []);

  const syncNow = useCallback(async () => {
    if (!navigator.onLine) {
      notify("Currently offline — changes remain queued safely.");
      return;
    }
    setSyncing(true);
    try {
      // 1. Flush offline upload queue
      const uploads = await offlineStore.getQueuedUploads();
      for (const u of uploads) {
        try {
          const blob = new Blob([u.blob], { type: u.mime_type });
          await api.uploadReceipt(blob, u.filename, u.doc_type, `offline-${u.id}`);
          await offlineStore.removeQueuedUpload(u.id);
        } catch {
          // keep queued for next retry
        }
      }
      // 2. Flush mutation queue
      const muts = await offlineStore.getQueuedMutations();
      if (muts.length) {
        const res = await api.syncPush(muts as unknown as Record<string, unknown>[]);
        for (const id of res.applied) await offlineStore.removeQueuedMutation(id);
        for (const rej of res.rejected) await offlineStore.removeQueuedMutation(rej.client_mutation_id);
        if (res.conflicts.length) {
          notify(`${res.conflicts.length} sync conflict(s) detected — review in Settings.`);
        }
      }
      await loadAll();
    } finally {
      setSyncing(false);
    }
  }, [loadAll, notify]);

  useEffect(() => {
    const onOnline = () => {
      setOnline(true);
      syncNow();
    };
    const onOffline = () => setOnline(false);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [syncNow]);

  const handleClerkState = useCallback((state: ClerkSessionState) => {
    setClerkState(state);
  }, []);

  // Restore existing session cleanly via Clerk (if enabled) or HttpOnly refresh cookie
  useEffect(() => {
    if (clerkEnabled) {
      if (!clerkState || !clerkState.loaded) return;
      if (!clerkState.signedIn) {
        setUser(null);
        setBooting(false);
        return;
      }
      (async () => {
        try {
          const me = await api.me();
          setUser(me);
        } catch {
          setUser(null);
        } finally {
          setBooting(false);
        }
      })();
      return;
    }

    (async () => {
      try {
        const refreshed = await tryRefresh();
        if (refreshed) {
          const me = await api.me();
          setUser(me);
        }
      } catch {
        clearStoredTokens();
      }
      setBooting(false);
    })();
  }, [clerkEnabled, clerkState?.loaded, clerkState?.signedIn]);

  useEffect(() => {
    if (user) loadAll();
  }, [user, loadAll]);

  async function logout() {
    if (clerkEnabled && clerkState?.signedIn) {
      try {
        await clerkState.signOut();
      } catch {
        // ignore sign-out error
      }
    } else {
      try {
        await api.logout();
      } catch {
        // ignore network error on logout
      }
    }
    clearStoredTokens();
    await offlineStore.clearAll();
    setUser(null);
    setAuthScreen("landing");
    setPage("dashboard");
  }

  function openReceipt(id: string) {
    setSelectedReceiptId(id);
    setPage("receipt_detail");
    setSidebarOpen(false);
  }

  function navigate(target: Page) {
    setPage(target);
    setSidebarOpen(false);
  }

  const bridgeEl = clerkEnabled ? <ClerkBridge onState={handleClerkState} /> : null;

  if (booting) {
    return (
      <>
        {bridgeEl}
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", color: "var(--text-secondary)" }}>
          Loading SpendGuard AI...
        </div>
      </>
    );
  }

  if (!user) {
    if (clerkEnabled && clerkState) {
      return (
        <>
          {bridgeEl}
          <LandingView
            theme={theme}
            onToggleTheme={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            onSignIn={() => clerkState.openSignIn()}
            onGetStarted={() => clerkState.openSignUp()}
          />
        </>
      );
    }
    if (authScreen === "landing") {
      return (
        <>
          {bridgeEl}
          <LandingView
            theme={theme}
            onToggleTheme={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            onSignIn={() => setAuthScreen("login")}
            onGetStarted={() => setAuthScreen("register")}
          />
        </>
      );
    }
    return (
      <>
        {bridgeEl}
        <AuthView
          initialMode={authScreen}
          onBack={() => setAuthScreen("landing")}
          onAuth={(u) => setUser(u)}
        />
      </>
    );
  }

  const unreadCount = notifications.filter((n) => !n.is_read).length;
  const reviewCount = receipts.filter((r) => r.needs_review).length;
  const currency = user.default_currency || "INR";

  const filteredReceipts = receipts.filter((r) => {
    if (catFilter && r.category !== catFilter) return false;
    if (reviewOnly && !r.needs_review) return false;
    if (dupOnly && !r.is_duplicate) return false;
    if (gstOnly && !r.merchant_gstin && (!r.tax_total || Number(r.tax_total) <= 0)) return false;
    if (searchQ.trim()) {
      const q = searchQ.toLowerCase();
      return (
        (r.merchant_name || "").toLowerCase().includes(q) ||
        (r.invoice_number || "").toLowerCase().includes(q) ||
        (r.merchant_gstin || "").toLowerCase().includes(q) ||
        (r.serial_number || "").toLowerCase().includes(q) ||
        r.category.toLowerCase().includes(q) ||
        r.original_filename.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const expiringWarranties = receipts
    .filter((r) => r.warranty_expiry && (daysUntil(r.warranty_expiry) ?? -1) >= 0)
    .sort((a, b) => (a.warranty_expiry || "").localeCompare(b.warranty_expiry || ""));

  const upcomingReturns = receipts
    .filter((r) => r.return_deadline && (daysUntil(r.return_deadline) ?? -1) >= 0)
    .sort((a, b) => (a.return_deadline || "").localeCompare(b.return_deadline || ""));

  const pageTitle: Record<Page, string> = {
    dashboard: "Dashboard",
    upload: "Scan & Upload",
    receipts: "Purchases & Invoices",
    receipt_detail: "Invoice Details",
    products: "Product Lifecycle",
    warranties: "Warranties & Returns",
    intelligence: "Ask SpendGuard",
    notifications: "Notifications",
    settings: "Settings & Privacy",
  };

  return (
    <>
      {bridgeEl}
      <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-brand">
          <div className="brand-mark" style={{ width: 28, height: 28, borderRadius: 7 }}>
            <ShieldCheck size={16} />
          </div>
          <span>SpendGuard AI</span>
        </div>

        <button type="button" className={`nav-item ${page === "dashboard" ? "active" : ""}`} onClick={() => navigate("dashboard")}>
          <LayoutDashboard size={17} /> Dashboard
        </button>
        <button type="button" className={`nav-item ${page === "upload" ? "active" : ""}`} onClick={() => navigate("upload")}>
          <Upload size={17} /> Scan &amp; Upload
          {queuedCount > 0 && <span className="nav-badge">{queuedCount}</span>}
        </button>

        <div className="nav-section-label">Vault</div>
        <button type="button" className={`nav-item ${page === "receipts" || page === "receipt_detail" ? "active" : ""}`} onClick={() => navigate("receipts")}>
          <ReceiptIcon size={17} /> Purchases
          {reviewCount > 0 && <span className="nav-badge">{reviewCount}</span>}
        </button>
        <button type="button" className={`nav-item ${page === "products" ? "active" : ""}`} onClick={() => navigate("products")}>
          <Package size={17} /> Products
        </button>
        <button type="button" className={`nav-item ${page === "warranties" ? "active" : ""}`} onClick={() => navigate("warranties")}>
          <Clock size={17} /> Warranties &amp; Returns
        </button>

        <div className="nav-section-label">Insights</div>
        <button type="button" className={`nav-item ${page === "intelligence" ? "active" : ""}`} onClick={() => navigate("intelligence")}>
          <Sparkles size={17} /> Ask SpendGuard
        </button>
        <button type="button" className={`nav-item ${page === "notifications" ? "active" : ""}`} onClick={() => navigate("notifications")}>
          <Bell size={17} /> Notifications
          {unreadCount > 0 && <span className="nav-badge danger">{unreadCount}</span>}
        </button>
        <button type="button" className={`nav-item ${page === "settings" ? "active" : ""}`} onClick={() => navigate("settings")}>
          <Settings size={17} /> Settings &amp; Sync
          {conflicts.length > 0 && <span className="nav-badge danger">{conflicts.length}</span>}
        </button>

        <div className="sidebar-footer">
          <div className="user-chip">
            {clerkEnabled && clerkState?.signedIn ? (
              <ClerkUserMenu />
            ) : (
              <div className="user-avatar">{(user.full_name || user.email)[0].toUpperCase()}</div>
            )}
            <div className="user-meta">
              <div className="user-name">{user.full_name}</div>
              <div className="user-email">{user.email}</div>
            </div>
          </div>
          <button type="button" className="nav-item" onClick={logout}>
            <LogOut size={16} /> Sign out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button type="button" className="btn btn-ghost mobile-menu-btn" onClick={() => setSidebarOpen((v) => !v)} aria-label="Toggle navigation">
              <Menu size={20} />
            </button>
            <div className="topbar-title">{pageTitle[page]}</div>
          </div>
          <div className="topbar-right">
            <button type="button" className="sync-pill" onClick={syncNow} title="Click to synchronize now">
              <span className={`sync-dot ${syncing ? "syncing" : online ? "" : "offline"}`} />
              {syncing ? "Syncing..." : online ? (queuedCount ? `Online · ${queuedCount} queued` : "Synced") : "Offline"}
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
              aria-label="Toggle dark mode"
            >
              {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
            </button>
          </div>
        </header>

        <main className="page-content">
          {page === "dashboard" && (
            <div className="stack">
              <div className="page-header">
                <div>
                  <h1>Good {new Date().getHours() < 12 ? "morning" : new Date().getHours() < 18 ? "afternoon" : "evening"}, {user.full_name.split(" ")[0]}</h1>
                  <p>Here is your purchase vault, warranty coverage, and tax summary.</p>
                </div>
                <div style={{ display: "flex", gap: 10 }}>
                  <button type="button" className="btn btn-secondary" onClick={() => navigate("intelligence")}>
                    <Sparkles size={15} /> Ask AI
                  </button>
                  <button type="button" className="btn btn-primary" onClick={() => navigate("upload")}>
                    <Upload size={15} /> Upload Receipt
                  </button>
                </div>
              </div>

              <div className="kpi-grid">
                <div className="kpi-card">
                  <div className="kpi-label">Total Recorded Spend</div>
                  <div className="kpi-value">{formatMoney(analytics?.summary.total_spend ?? 0, currency)}</div>
                  <div className="kpi-foot">{analytics?.summary.total_receipts ?? receipts.length} invoices stored</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">GST / Tax Recorded</div>
                  <div className="kpi-value">{formatMoney(analytics?.summary.total_tax ?? 0, currency)}</div>
                  <div className="kpi-foot">From extracted invoices</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Active Warranties</div>
                  <div className="kpi-value">{analytics?.summary.active_warranties ?? expiringWarranties.length}</div>
                  <div className="kpi-foot">{analytics?.summary.expiring_warranties_30d ?? 0} expiring within 30 days</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Pending Review</div>
                  <div className="kpi-value">{analytics?.summary.needs_review_count ?? reviewCount}</div>
                  <div className="kpi-foot">{analytics?.summary.duplicate_count ?? 0} duplicate(s) flagged</div>
                </div>
              </div>

              <form
                className="ask-bar"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (quickAsk.trim()) navigate("intelligence");
                }}
              >
                <Search size={17} color="var(--text-muted)" />
                <input
                  value={quickAsk}
                  onChange={(e) => setQuickAsk(e.target.value)}
                  placeholder="Ask: “Where did I buy my laptop?” or “How much on electronics this year?”"
                />
                <button type="submit" className="btn btn-primary btn-sm">Ask</button>
              </form>

              <div className="grid-asymmetric">
                <div className="card">
                  <div className="card-header">
                    <span className="card-title">Monthly Spending Trend</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => navigate("intelligence")}>Full analytics</button>
                  </div>
                  <MonthlySpendChart data={analytics?.monthly_trend || []} currency={currency} />
                </div>

                <div className="card">
                  <div className="card-header">
                    <span className="card-title">Top Categories</span>
                  </div>
                  <HorizontalBreakdown items={analytics?.by_category || []} currency={currency} labelKey="category" />
                </div>
              </div>

              <div className="grid-2">
                <div className="card">
                  <div className="card-header">
                    <span className="card-title">Recent Purchases</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => navigate("receipts")}>View all</button>
                  </div>
                  {receipts.length === 0 ? (
                    <div className="empty-state" style={{ padding: "24px 12px" }}>
                      <p>No receipts yet. Upload a PDF, photo, or email invoice to get started.</p>
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => navigate("upload")}>Upload first receipt</button>
                    </div>
                  ) : (
                    <div className="table-wrap">
                      <table className="data-table">
                        <tbody>
                          {receipts.slice(0, 6).map((r) => (
                            <tr key={r.id} onClick={() => openReceipt(r.id)}>
                              <td>
                                <div style={{ fontWeight: 600 }}>{r.merchant_name || r.original_filename}</div>
                                <div className="card-sub">{r.purchase_date || "Undated"} · {r.category}</div>
                              </td>
                              <td>
                                {r.is_duplicate ? <span className="badge badge-amber">Duplicate</span> : r.is_verified ? <span className="badge badge-green">Verified</span> : r.needs_review ? <span className="badge badge-amber">Review</span> : null}
                              </td>
                              <td className="tabular" style={{ textAlign: "right", fontWeight: 600 }}>
                                {formatMoney(r.total_amount, r.currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="card">
                  <div className="card-header">
                    <span className="card-title">Upcoming Deadlines</span>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => navigate("warranties")}>Manage</button>
                  </div>
                  {expiringWarranties.length === 0 && upcomingReturns.length === 0 ? (
                    <div className="empty-state" style={{ padding: "24px 12px" }}>
                      <p>No upcoming warranty expirations or return deadlines documented.</p>
                    </div>
                  ) : (
                    <div className="stack" style={{ gap: 10 }}>
                      {upcomingReturns.slice(0, 3).map((r) => (
                        <div key={`ret-${r.id}`} onClick={() => openReceipt(r.id)} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", cursor: "pointer", padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 8 }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13 }}>{r.merchant_name || r.original_filename}</div>
                            <div className="card-sub">Return deadline: {r.return_deadline}</div>
                          </div>
                          <span className="badge badge-amber">{daysUntil(r.return_deadline)}d left</span>
                        </div>
                      ))}
                      {expiringWarranties.slice(0, 4).map((r) => (
                        <div key={`war-${r.id}`} onClick={() => openReceipt(r.id)} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", cursor: "pointer", padding: "8px 10px", border: "1px solid var(--border)", borderRadius: 8 }}>
                          <div>
                            <div style={{ fontWeight: 600, fontSize: 13 }}>{r.merchant_name || r.original_filename}</div>
                            <div className="card-sub">Warranty ends: {r.warranty_expiry}</div>
                          </div>
                          <span className={`badge ${(daysUntil(r.warranty_expiry) ?? 99) <= 30 ? "badge-amber" : "badge-green"}`}>
                            {daysUntil(r.warranty_expiry)}d left
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {page === "upload" && (
            <UploadView online={online} onUploaded={loadAll} onOpenReceipt={openReceipt} onNotify={notify} />
          )}

          {page === "receipts" && (
            <div className="stack">
              <div className="page-header">
                <div>
                  <h1>Purchases &amp; Invoices</h1>
                  <p>{filteredReceipts.length} of {receipts.length} stored documents shown.</p>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => api.downloadCsv()}>
                    <Download size={14} /> Export CSV
                  </button>
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => navigate("upload")}>
                    <Upload size={14} /> Upload
                  </button>
                </div>
              </div>

              <div className="filter-bar">
                <input
                  className="input"
                  value={searchQ}
                  onChange={(e) => setSearchQ(e.target.value)}
                  placeholder="Search merchant, invoice #, GSTIN, serial..."
                />
                <select className="select" value={catFilter} onChange={(e) => setCatFilter(e.target.value)}>
                  <option value="">All categories</option>
                  {["Electronics", "Appliances", "Repairs & Service", "Furniture & Home", "Groceries & Dining", "Apparel & Footwear", "Travel & Transport", "Health & Pharmacy", "Software & Subscriptions", "Other"].map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <button type="button" className={`btn btn-sm ${reviewOnly ? "btn-primary" : "btn-secondary"}`} onClick={() => setReviewOnly((v) => !v)}>Needs review</button>
                <button type="button" className={`btn btn-sm ${dupOnly ? "btn-primary" : "btn-secondary"}`} onClick={() => setDupOnly((v) => !v)}>Duplicates</button>
                <button type="button" className={`btn btn-sm ${gstOnly ? "btn-primary" : "btn-secondary"}`} onClick={() => setGstOnly((v) => !v)}>GST invoices</button>
              </div>

              <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Merchant / Document</th>
                        <th>Date</th>
                        <th>Category</th>
                        <th>Invoice #</th>
                        <th>Status</th>
                        <th style={{ textAlign: "right" }}>Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredReceipts.map((r) => (
                        <tr key={r.id} onClick={() => openReceipt(r.id)}>
                          <td>
                            <div style={{ fontWeight: 600 }}>{r.merchant_name || r.original_filename}</div>
                            {r.merchant_gstin && <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>GSTIN {r.merchant_gstin}</div>}
                          </td>
                          <td className="tabular">{r.purchase_date || "—"}</td>
                          <td><span className="badge badge-neutral">{r.category}</span></td>
                          <td className="mono">{r.invoice_number || "—"}</td>
                          <td>
                            {r.is_duplicate ? <span className="badge badge-amber">Duplicate</span>
                              : r.is_verified ? <span className="badge badge-green">Verified</span>
                              : r.needs_review ? <span className="badge badge-amber">Review ({Math.round(r.overall_confidence * 100)}%)</span>
                              : <span className="badge badge-blue">Ready ({Math.round(r.overall_confidence * 100)}%)</span>}
                          </td>
                          <td className="tabular" style={{ textAlign: "right", fontWeight: 600 }}>{formatMoney(r.total_amount, r.currency)}</td>
                        </tr>
                      ))}
                      {filteredReceipts.length === 0 && (
                        <tr style={{ cursor: "default" }}>
                          <td colSpan={6} className="empty-state">No receipts match your filters.</td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {page === "receipt_detail" && selectedReceiptId && (
            <ReceiptDetailView
              receiptId={selectedReceiptId}
              products={products}
              onBack={() => navigate("receipts")}
              onChanged={loadAll}
              onNotify={notify}
            />
          )}

          {page === "products" && (
            <ProductsView products={products} onReload={loadAll} onOpenReceipt={openReceipt} onNotify={notify} />
          )}

          {page === "warranties" && (
            <div className="stack">
              <div className="page-header">
                <div>
                  <h1>Warranties &amp; Return Deadlines</h1>
                  <p>Only explicitly documented coverage and return windows are tracked — never fabricated.</p>
                </div>
              </div>
              <div className="grid-2">
                <div className="card">
                  <div className="card-header"><span className="card-title">Active Return Windows ({upcomingReturns.length})</span></div>
                  {upcomingReturns.length === 0 ? <p className="card-sub">No active return deadlines.</p> : (
                    <div className="stack" style={{ gap: 10 }}>
                      {upcomingReturns.map((r) => (
                        <div key={r.id} onClick={() => openReceipt(r.id)} style={{ cursor: "pointer", display: "flex", justifyContent: "space-between", padding: 12, border: "1px solid var(--border)", borderRadius: 8 }}>
                          <div>
                            <strong>{r.merchant_name || r.original_filename}</strong>
                            <div className="card-sub">Deadline: {r.return_deadline} · {formatMoney(r.total_amount, r.currency)}</div>
                          </div>
                          <span className="badge badge-amber">{daysUntil(r.return_deadline)}d left</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="card">
                  <div className="card-header"><span className="card-title">Active Warranties ({expiringWarranties.length})</span></div>
                  {expiringWarranties.length === 0 ? <p className="card-sub">No active warranties documented yet.</p> : (
                    <div className="stack" style={{ gap: 10 }}>
                      {expiringWarranties.map((r) => {
                        const d = daysUntil(r.warranty_expiry) ?? 0;
                        return (
                          <div key={r.id} onClick={() => openReceipt(r.id)} style={{ cursor: "pointer", display: "flex", justifyContent: "space-between", padding: 12, border: "1px solid var(--border)", borderRadius: 8 }}>
                            <div>
                              <strong>{r.merchant_name || r.original_filename}</strong>
                              <div className="card-sub">Expires: {r.warranty_expiry} · {formatMoney(r.total_amount, r.currency)}</div>
                            </div>
                            <span className={`badge ${d <= 30 ? "badge-amber" : "badge-green"}`}>{d}d left</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {page === "intelligence" && (
            <IntelligenceView
              analytics={analytics}
              initialQuestion={quickAsk}
              onConsumeInitialQuestion={() => setQuickAsk("")}
              onOpenReceipt={openReceipt}
              onOpenProduct={() => navigate("products")}
            />
          )}

          {page === "notifications" && (
            <div className="stack">
              <div className="page-header">
                <div>
                  <h1>Notifications</h1>
                  <p>Warranty expirations, return deadlines, duplicate invoice alerts, and sync status.</p>
                </div>
                {unreadCount > 0 && (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={async () => {
                      await api.markAllNotificationsRead();
                      loadAll();
                    }}
                  >
                    Mark all read
                  </button>
                )}
              </div>
              <div className="card">
                {notifications.length === 0 ? (
                  <div className="empty-state"><p>You are all caught up.</p></div>
                ) : (
                  <div className="stack" style={{ gap: 10 }}>
                    {notifications.map((n) => (
                      <div
                        key={n.id}
                        style={{
                          padding: "12px 14px",
                          borderRadius: 8,
                          border: "1px solid var(--border)",
                          background: n.is_read ? "transparent" : "var(--bg-subtle)",
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 12,
                        }}
                      >
                        <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
                          {n.severity === "critical" || n.severity === "warning" ? (
                            <AlertTriangle size={16} color="var(--amber)" style={{ marginTop: 2 }} />
                          ) : (
                            <Bell size={16} color="var(--primary)" style={{ marginTop: 2 }} />
                          )}
                          <div>
                            <div style={{ fontWeight: 600 }}>{n.title}</div>
                            <div className="card-sub">{n.message}</div>
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 8 }}>
                          {n.entity_type === "receipt" && n.entity_id && (
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => openReceipt(n.entity_id!)}>Open</button>
                          )}
                          {!n.is_read && (
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={async () => {
                                await api.markNotificationRead(n.id);
                                loadAll();
                              }}
                            >
                              Done
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {page === "settings" && (
            <SettingsView
              user={user}
              conflicts={conflicts}
              onUserUpdated={setUser}
              onLoggedOut={() => setUser(null)}
              onSyncNow={syncNow}
              onNotify={notify}
            />
          )}
        </main>
      </div>

      {toast && <div className="toast" role="status">{toast}</div>}
      </div>
    </>
  );
}
