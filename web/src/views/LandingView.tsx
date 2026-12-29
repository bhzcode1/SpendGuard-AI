import {
  ArrowRight,
  Camera,
  Check,
  Database,
  FileText,
  Lock,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";

export function LandingView({
  theme,
  onToggleTheme,
  onSignIn,
  onGetStarted,
}: {
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onSignIn: () => void;
  onGetStarted: () => void;
}) {
  return (
    <div className="site-shell">
      <header className="site-header">
        <div className="site-container site-header-inner">
          <a href="#top" className="site-brand" aria-label="SpendGuard AI Home">
            <span className="brand-mark">
              <ShieldCheck size={18} />
            </span>
            <span>SpendGuard AI</span>
          </a>

          <nav className="site-nav" aria-label="Primary navigation">
            <a href="#features">Capabilities</a>
            <a href="#how-it-works">How It Works</a>
            <a href="#ai-engine">AI Engine</a>
            <a href="#security">Security</a>
          </nav>

          <div className="site-header-actions">
            <button
              id="site-theme-toggle"
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={onToggleTheme}
              aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`}
            >
              {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
            </button>
            <button id="site-signin-btn" type="button" className="btn btn-secondary btn-sm" onClick={onSignIn}>
              Sign in
            </button>
            <button id="site-get-started-btn" type="button" className="btn btn-primary btn-sm" onClick={onGetStarted}>
              Get started
            </button>
          </div>
        </div>
      </header>

      <main id="top">
        {/* Hero */}
        <section className="site-hero">
          <div className="site-container site-hero-grid">
            <div className="site-hero-copy">
              <h1>Every purchase, warranty, and tax invoice — kept accurate and ready.</h1>
              <p className="site-lead">
                SpendGuard AI turns photographed receipts, scanned PDFs, and email invoices into a
                private, searchable ownership vault with Indian GSTIN mod-36 validation, repair
                ledgers, and local AI extraction.
              </p>
              <div className="site-hero-cta">
                <button id="hero-start-btn" type="button" className="btn btn-primary" onClick={onGetStarted}>
                  Open your vault <ArrowRight size={16} />
                </button>
                <button id="hero-signin-btn" type="button" className="btn btn-secondary" onClick={onSignIn}>
                  Sign in to existing account
                </button>
              </div>
              <dl className="site-metrics">
                <div>
                  <dt className="tabular">97.0%</dt>
                  <dd>Field exact-match accuracy</dd>
                </div>
                <div>
                  <dt className="tabular">30 ms</dt>
                  <dd>Deterministic p50 latency</dd>
                </div>
                <div>
                  <dt className="tabular">0 tokens</dt>
                  <dd>On SQL-first queries</dd>
                </div>
              </dl>
            </div>

            <aside className="site-preview-sheet" aria-label="Sample SpendGuard AI vault summary">
              <div className="site-sheet-head">
                <div>
                  <div className="site-sheet-kicker">Tax Invoice &amp; Original Copy</div>
                  <div className="site-sheet-merchant">MacBook Air M3 (13-inch)</div>
                </div>
                <span className="site-sheet-status">Verified</span>
              </div>

              <div className="site-sheet-figures">
                <div>
                  <span>Total Vault Spend</span>
                  <strong className="tabular">₹2,00,889</strong>
                </div>
                <div>
                  <span>GST Recorded</span>
                  <strong className="tabular">₹30,644.08</strong>
                </div>
              </div>

              <div className="site-sheet-rows">
                <div className="site-sheet-row">
                  <span>Original file</span>
                  <span className="mono">macbook_air_m3.pdf</span>
                </div>
                <div className="site-sheet-row">
                  <span>Warranty coverage</span>
                  <span className="tabular">Active · 22d left</span>
                </div>
                <div className="site-sheet-row">
                  <span>Repair spend logged</span>
                  <span className="tabular">₹14,500.00</span>
                </div>
                <div className="site-sheet-row">
                  <span>GSTIN checksum</span>
                  <span className="mono">Mod-36 valid</span>
                </div>
              </div>
            </aside>
          </div>
        </section>

        {/* Capabilities */}
        <section id="features" className="site-section">
          <div className="site-container">
            <div className="site-section-head">
              <h2>Built for complete ownership records</h2>
              <p>Everything needed from the day you buy a product to filing a warranty claim or reviewing annual tax spend.</p>
            </div>

            <div className="site-feature-grid">
              <article className="site-feature">
                <Camera size={20} className="site-feature-icon" />
                <h3>Take Photo or Upload Bills</h3>
                <p>Capture paper receipts with your native camera, desktop live scanner, or upload JPG, PNG, PDF, and email invoices up to 20 MB.</p>
              </article>
              <article className="site-feature">
                <FileText size={20} className="site-feature-icon" />
                <h3>Bill Format &amp; Original Image</h3>
                <p>Every record preserves the immutable original image or PDF alongside a clean, printable tax-invoice summary and raw OCR text.</p>
              </article>
              <article className="site-feature">
                <ShieldCheck size={20} className="site-feature-icon" />
                <h3>Warranties &amp; Return Windows</h3>
                <p>Tracks only explicitly documented coverage and return deadlines with countdown alerts — missing terms are never fabricated.</p>
              </article>
              <article className="site-feature">
                <Database size={20} className="site-feature-icon" />
                <h3>GSTIN &amp; Duplicate Detection</h3>
                <p>Mod-36 GSTIN verification, CGST/SGST/IGST splits, and multi-signal duplicate detection that excludes copies from analytics safely.</p>
              </article>
              <article className="site-feature">
                <Sparkles size={20} className="site-feature-icon" />
                <h3>SQL-First Purchase Assistant</h3>
                <p>Ask natural-language questions on spend, GST paid, top merchants, or repair costs using parameterized PostgreSQL queries.</p>
              </article>
              <article className="site-feature">
                <Lock size={20} className="site-feature-icon" />
                <h3>Offline-First Across Devices</h3>
                <p>Web IndexedDB and Flutter SQLite vaults keep receipts accessible offline, syncing idempotently with explicit conflict resolution.</p>
              </article>
            </div>
          </div>
        </section>

        {/* How It Works */}
        <section id="how-it-works" className="site-section site-section-alt">
          <div className="site-container">
            <div className="site-section-head">
              <h2>How it works</h2>
              <p>A deliberate three-step workflow designed for accuracy, speed, and zero surprises.</p>
            </div>

            <div className="site-steps">
              <div className="site-step">
                <span className="site-step-num tabular">01</span>
                <h3>Capture or upload</h3>
                <p>Snap a receipt photo on mobile, drop PDFs in the browser, or import <code>.eml</code> invoices. Original bytes are stored immediately with <code>0600</code> permissions.</p>
              </div>
              <div className="site-step">
                <span className="site-step-num tabular">02</span>
                <h3>Verify structured data</h3>
                <p>Tier 0 rules and Tesseract 5 extract fields first; uncertain scans optionally escalate to local Ollama (<code>qwen2.5:3b</code>) with evidence snippets.</p>
              </div>
              <div className="site-step">
                <span className="site-step-num tabular">03</span>
                <h3>Track lifecycle &amp; claims</h3>
                <p>Link purchase invoices to products, log repair bills, monitor expiring warranties, and export formula-safe CSV or claim packets anytime.</p>
              </div>
            </div>
          </div>
        </section>

        {/* AI Engine */}
        <section id="ai-engine" className="site-section">
          <div className="site-container site-split">
            <div className="site-section-head" style={{ marginBottom: 0 }}>
              <h2>Hybrid local-first AI architecture</h2>
              <p>
                Most invoices finish in milliseconds without calling an LLM at all. When messy scans
                need deeper interpretation, local Ollama handles extraction privately at zero marginal cost.
              </p>
              <ul className="site-check-list">
                <li><Check size={16} /> Evidence grounding flags unverified AI guesses for manual review</li>
                <li><Check size={16} /> Singleflight deduplication prevents duplicate LLM calls under races</li>
                <li><Check size={16} /> SHA-256 extraction cache bypasses repeated document processing</li>
                <li><Check size={16} /> Optional cloud providers redact emails, phones, cards, and PAN first</li>
              </ul>
            </div>

            <div className="site-tiers">
              <div className="site-tier">
                <div className="site-tier-head">
                  <strong>Tier 0 · Deterministic + Tesseract 5</strong>
                  <span className="mono">Primary</span>
                </div>
                <p>Fast-path PDF extraction, image deskewing, GSTIN mod-36 validation, and strict rule checks. Zero API tokens.</p>
              </div>
              <div className="site-tier">
                <div className="site-tier-head">
                  <strong>Tier 2 · Local Ollama (<code>qwen2.5:3b</code>)</strong>
                  <span className="mono">$0.00 / doc</span>
                </div>
                <p>Invoked only below confidence threshold <code>0.72</code> with targeted-field prompts, JSON validation, and circuit-breaker fallback.</p>
              </div>
              <div className="site-tier">
                <div className="site-tier-head">
                  <strong>Optional · Gemini / OpenAI-Compatible</strong>
                  <span className="mono">Bring your key</span>
                </div>
                <p>Plugs into the same modular provider interface with PII redaction when cloud escalation is explicitly enabled.</p>
              </div>
            </div>
          </div>
        </section>

        {/* Security */}
        <section id="security" className="site-section site-section-alt">
          <div className="site-container site-security-band">
            <div>
              <h2>Designed for sensitive personal financial records</h2>
              <p>
                Every receipt, tax number, and repair record is tenant-isolated and protected with
                production-grade defaults.
              </p>
            </div>
            <ul className="site-security-list">
              <li>Argon2id password hashing &amp; rotation revocation</li>
              <li>HttpOnly, SameSite=Lax refresh cookies</li>
              <li>Sandboxed CSP headers on file downloads</li>
              <li>Append-only audit logs &amp; JSON/CSV export</li>
              <li>Optional Fernet encryption at rest</li>
              <li>Full cascading account &amp; file erasure</li>
            </ul>
          </div>
        </section>

        {/* Final CTA */}
        <section className="site-cta">
          <div className="site-container site-cta-inner">
            <h2>Ready to organize your purchase vault?</h2>
            <p>Create an account to start scanning bills, tracking warranties, and querying your spending privately.</p>
            <div className="site-hero-cta" style={{ justifyContent: "center" }}>
              <button type="button" className="btn btn-primary" onClick={onGetStarted}>
                Create account <ArrowRight size={16} />
              </button>
              <button type="button" className="btn btn-secondary" onClick={onSignIn}>
                Sign in
              </button>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <div className="site-container site-footer-inner">
          <div className="site-brand">
            <span className="brand-mark">
              <ShieldCheck size={16} />
            </span>
            <span>SpendGuard AI</span>
          </div>
          <div className="site-footer-links">
            <a href="#features">Capabilities</a>
            <a href="#ai-engine">AI Engine</a>
            <a href="#security">Security</a>
            <button type="button" onClick={onSignIn}>Sign in</button>
          </div>
          <div className="site-footer-note">Personal Purchase Intelligence &amp; Product Lifecycle Platform</div>
        </div>
      </footer>
    </div>
  );
}
