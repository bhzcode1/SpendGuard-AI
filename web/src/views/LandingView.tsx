import { useEffect, useRef, useState } from "react";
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
import heroSculpture from "../assets/hero-vault-sculpture.webp";
import "./LandingView.css";

const ABOUT_WORDS_BEFORE = [
  "Every",
  "receipt,",
  "tax",
  "invoice,",
  "warranty",
  "card,",
  "and",
  "repair",
  "bill",
  "belongs",
  "in",
  "one",
];

const ABOUT_WORDS_AFTER = [
  "private,",
  "verifiable",
  "vault",
  "—",
  "built",
  "for",
  "Indian",
  "GST,",
  "offline",
  "reliability,",
  "and",
  "zero-cost",
  "local",
  "AI.",
];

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
  const [menuOpen, setMenuOpen] = useState(false);
  const [donutsReady, setDonutsReady] = useState(false);
  const [litCount, setLitCount] = useState(0);
  const [statAccuracy, setStatAccuracy] = useState(97.0);
  const [statLatency, setStatLatency] = useState(30);
  const [statsStarted, setStatsStarted] = useState(false);

  const navWrapRef = useRef<HTMLDivElement>(null);
  const heroRef = useRef<HTMLElement>(null);
  const sculptureRef = useRef<HTMLDivElement>(null);
  const nodeRef = useRef<HTMLButtonElement>(null);
  const statementRef = useRef<HTMLDivElement>(null);
  const statsRef = useRef<HTMLDivElement>(null);
  const sheenRef = useRef<HTMLDivElement>(null);

  const totalStatementWords = ABOUT_WORDS_BEFORE.length + ABOUT_WORDS_AFTER.length;

  // Trigger hero donut animations on mount
  useEffect(() => {
    const id = window.requestAnimationFrame(() => setDonutsReady(true));
    return () => window.cancelAnimationFrame(id);
  }, []);

  // Close dropdown menu on outside click or Escape
  useEffect(() => {
    if (!menuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (navWrapRef.current && !navWrapRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  // Smooth rAF cursor parallax for hero sculpture & floating asterisk node
  useEffect(() => {
    const hero = heroRef.current;
    if (!hero) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;

    let rafId = 0;
    let tx = 0;
    let ty = 0;
    let cx = 0;
    let cy = 0;

    const tick = () => {
      cx += (tx - cx) * 0.08;
      cy += (ty - cy) * 0.08;
      if (sculptureRef.current) {
        sculptureRef.current.style.setProperty("--px", `${(cx * 16).toFixed(2)}px`);
        sculptureRef.current.style.setProperty("--py", `${(cy * 12).toFixed(2)}px`);
        sculptureRef.current.style.setProperty("--pry", `${(cx * 7).toFixed(2)}deg`);
        sculptureRef.current.style.setProperty("--prx", `${(-cy * 5).toFixed(2)}deg`);
      }
      if (nodeRef.current) {
        nodeRef.current.style.setProperty("--ry", `${(cx * 18).toFixed(2)}deg`);
        nodeRef.current.style.setProperty("--rx", `${(-cy * 18).toFixed(2)}deg`);
      }
      if (Math.abs(tx - cx) > 0.002 || Math.abs(ty - cy) > 0.002) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };

    const onMove = (e: PointerEvent) => {
      const r = hero.getBoundingClientRect();
      tx = ((e.clientX - r.left) / r.width - 0.5) * 2;
      ty = ((e.clientY - r.top) / r.height - 0.5) * 2;
      if (!rafId) rafId = window.requestAnimationFrame(tick);
    };
    const onLeave = () => {
      tx = 0;
      ty = 0;
      if (!rafId) rafId = window.requestAnimationFrame(tick);
    };

    hero.addEventListener("pointermove", onMove);
    hero.addEventListener("pointerleave", onLeave);
    return () => {
      hero.removeEventListener("pointermove", onMove);
      hero.removeEventListener("pointerleave", onLeave);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, []);

  // Scroll-driven word-by-word illumination inside the About statement
  useEffect(() => {
    const el = statementRef.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setLitCount(totalStatementWords);
      return;
    }

    let rafId = 0;
    const update = () => {
      rafId = 0;
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight || 800;
      const start = vh * 0.9;
      const end = vh * 0.28;
      const progress = Math.max(0, Math.min(1, (start - r.top) / Math.max(1, start - end + r.height * 0.4)));
      setLitCount(Math.round(progress * totalStatementWords));
    };

    const onScroll = () => {
      if (!rafId) rafId = window.requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [totalStatementWords]);

  // Animated stats counter triggered via IntersectionObserver
  useEffect(() => {
    const el = statsRef.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setStatsStarted(true);
      setStatAccuracy(97.0);
      setStatLatency(30);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting) && !statsStarted) {
          setStatsStarted(true);
          observer.disconnect();
        }
      },
      { threshold: 0.35 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [statsStarted]);

  useEffect(() => {
    if (!statsStarted) return;
    const start = performance.now();
    const duration = 950;
    let rafId = 0;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setStatAccuracy(Number((97.0 * eased).toFixed(1)));
      setStatLatency(Math.round(30 * eased));
      if (t < 1) rafId = window.requestAnimationFrame(step);
    };
    rafId = window.requestAnimationFrame(step);
    return () => window.cancelAnimationFrame(rafId);
  }, [statsStarted]);

  const handleCardMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const card = e.currentTarget;
    const r = card.getBoundingClientRect();
    card.style.setProperty("--gx", `${(((e.clientX - r.left) / r.width) * 100).toFixed(1)}%`);
    card.style.setProperty("--gy", `${(((e.clientY - r.top) / r.height) * 100).toFixed(1)}%`);
  };

  const handleSheenMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const panel = sheenRef.current;
    if (!panel) return;
    const r = panel.getBoundingClientRect();
    const pct = ((e.clientX - r.left) / r.width - 0.5) * 44;
    panel.style.setProperty("--sx", `${pct.toFixed(1)}%`);
  };

  const scrollToSection = (id: string) => {
    setMenuOpen(false);
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
  };

  // Donut geometry (r=22 -> circumference = 138.23)
  const C = 2 * Math.PI * 22;
  const spendRatio = 186389 / 200889; // Electronics share
  const gstRatio = 26144.08 / 30644.08; // CGST+SGST share vs IGST

  return (
    <div className="ostrel-site" id="top">
      {/* Floating Nav */}
      <nav className="os-nav" aria-label="Primary navigation">
        <div className="os-nav-left" ref={navWrapRef}>
          <div className="os-brand-wrap">
            <div className="os-brand-bar">
              <a href="#top" className="os-brand-pill" aria-label="SpendGuard AI Home">
                <span className="os-brand-mark" aria-hidden="true">
                  <ShieldCheck size={14} />
                </span>
                <span>SpendGuard AI</span>
              </a>
              <button
                id="site-menu-toggle"
                type="button"
                className="os-menu-toggle"
                aria-expanded={menuOpen}
                aria-controls="os-dropdown-menu"
                aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
                onClick={() => setMenuOpen((o) => !o)}
              >
                <span className="os-menu-lines" aria-hidden="true">
                  <span />
                  <span />
                </span>
              </button>
            </div>

            <div id="os-dropdown-menu" className={`os-dropdown${menuOpen ? " open" : ""}`} role="menu">
              <button type="button" role="menuitem" onClick={() => scrollToSection("about")}>
                <span>About Vault</span>
                <span className="os-drop-meta">01</span>
              </button>
              <button type="button" role="menuitem" onClick={() => scrollToSection("features")}>
                <span>Capabilities</span>
                <span className="os-drop-meta">02</span>
              </button>
              <button type="button" role="menuitem" onClick={() => scrollToSection("how-it-works")}>
                <span>How It Works</span>
                <span className="os-drop-meta">03</span>
              </button>
              <button type="button" role="menuitem" onClick={() => scrollToSection("ai-engine")}>
                <span>AI Engine</span>
                <span className="os-drop-meta">04</span>
              </button>
              <button type="button" role="menuitem" onClick={() => scrollToSection("security")}>
                <span>Security</span>
                <span className="os-drop-meta">05</span>
              </button>
              <div className="os-dropdown-sep" />
              <button
                id="site-theme-toggle"
                type="button"
                role="menuitem"
                onClick={() => {
                  onToggleTheme();
                  setMenuOpen(false);
                }}
              >
                <span>App theme</span>
                <span className="os-drop-meta" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                  {theme === "light" ? <Moon size={12} /> : <Sun size={12} />}
                  {theme === "light" ? "Dark" : "Light"}
                </span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  onSignIn();
                }}
              >
                <span>Log in to vault</span>
                <span className="os-drop-meta">→</span>
              </button>
            </div>
          </div>
        </div>

        <div className="os-nav-right">
          <button id="site-signin-btn" type="button" className="os-btn os-btn-ghost" onClick={onSignIn}>
            Log in
          </button>
          <button id="site-get-started-btn" type="button" className="os-btn os-btn-primary" onClick={onGetStarted}>
            Sign up
          </button>
        </div>
      </nav>

      <main>
        {/* Full-Viewport Editorial Hero */}
        <section className="os-hero" ref={heroRef}>
          {/* Animated SVG Circuit Wires */}
          <svg className="os-wires" viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
            <path className="os-wire-base" d="M 0 180 H 220 L 290 250 H 560" />
            <path className="os-wire-base" d="M 1440 210 H 1160 L 1090 280 H 870" />
            <path className="os-wire-base" d="M 140 900 V 640 L 230 550 H 520" />
            <path className="os-wire-base" d="M 1300 900 V 610 L 1200 510 H 920" />
            <path className="os-wire-base" d="M 720 0 V 140 L 660 200 H 460" />
            <path className="os-wire-base" d="M 0 540 H 190 L 260 470 H 480" />
            <path className="os-wire-base" d="M 1440 430 H 1240 L 1160 350 H 960" />

            <path className="os-wire-pulse" d="M 0 180 H 220 L 290 250 H 560" />
            <path className="os-wire-pulse p2" d="M 1440 210 H 1160 L 1090 280 H 870" />
            <path className="os-wire-pulse p3" d="M 140 900 V 640 L 230 550 H 520" />
            <path className="os-wire-pulse p2" d="M 1300 900 V 610 L 1200 510 H 920" />
            <path className="os-wire-pulse p3" d="M 0 540 H 190 L 260 470 H 480" />
          </svg>

          {/* Subtle Recessed Chips */}
          <div className="os-chip os-chip-a" aria-hidden="true">
            <span className="os-chip-dot" style={{ top: 10, right: 10 }} />
          </div>
          <div className="os-chip os-chip-b" aria-hidden="true">
            <span className="os-chip-dot" style={{ bottom: 10, left: 10 }} />
          </div>
          <div className="os-chip os-chip-c" aria-hidden="true">
            <span className="os-chip-dot" style={{ top: 8, left: 10 }} />
          </div>

          {/* Interactive 3D Asterisk Node */}
          <button
            ref={nodeRef}
            type="button"
            className="os-node"
            aria-label="Scroll to About SpendGuard AI"
            onClick={() => scrollToSection("about")}
          >
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round">
              <path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9" />
            </svg>
          </button>

          {/* Centered Display Headline */}
          <header className="os-hero-head">
            <div className="os-kicker-pill">
              <span className="os-kicker-dot" aria-hidden="true" />
              <span>Private by design · Local Ollama AI</span>
            </div>

            <h1 className="os-hero-title">
              <span className="os-word-mask">
                <span className="os-word d1">Smarter</span>
              </span>{" "}
              <span className="os-word-mask">
                <span className="os-word d2 muted">Purchase</span>
              </span>
              <br />
              <span className="os-word-mask">
                <span className="os-word d3 muted">Intelligence</span>
              </span>{" "}
              <span className="os-word-mask">
                <span className="os-word d4">Vault</span>
              </span>
            </h1>

            <p className="os-hero-sub">
              Photographed receipts, GSTIN mod-36 validation, warranty deadlines, and repair ledgers
              — indexed cleanly on your own stack.
            </p>

            <div className="os-hero-cta">
              <button id="hero-start-btn" type="button" className="os-btn os-btn-primary os-btn-lg" onClick={onGetStarted}>
                Get started <ArrowRight size={16} />
              </button>
              <button id="hero-signin-btn" type="button" className="os-btn os-btn-ghost os-btn-lg" onClick={onSignIn}>
                Sign in
              </button>
            </div>
          </header>

          {/* Centerpiece 3D Sculpture (bundled locally for strict CSP) */}
          <div className="os-centerpiece" aria-hidden="true">
            <div className="os-sculpture-stage" ref={sculptureRef}>
              <img
                src={heroSculpture}
                alt=""
                className="os-sculpture-img"
                width={505}
                height={640}
                decoding="async"
              />
              <span className="os-sculpture-shadow" />
            </div>
          </div>

          {/* Bottom Editorial Rail */}
          <div className="os-hero-bottom">
            <div className="os-info-block">
              <span className="os-info-label">/ Vault Info /</span>
              <p className="os-info-text">
                SpendGuard AI turns scanned bills, PDFs, and email invoices into structured,
                audit-ready ownership records — keeping original files immutable alongside parsed
                GST splits and warranty terms.
              </p>
              <span className="os-info-meta">Local Ollama · qwen2.5:3b · PostgreSQL 16</span>
            </div>

            <div className="os-kpi-deck" aria-label="Verified demo vault totals">
              <div className="os-kpi-card c1" onPointerMove={handleCardMove}>
                <div className="os-kpi-top">
                  <span className="os-kpi-label">Total Vault Spend</span>
                  <span className="os-kpi-pill">5 Bills</span>
                </div>
                <div className="os-kpi-body">
                  <div>
                    <div className="os-kpi-value">₹2,00,889</div>
                    <div className="os-kpi-sub">
                      Electronics ₹1,86,389 · Repairs ₹14,500 · 1 dup excluded
                    </div>
                  </div>
                  <svg className="os-donut" viewBox="0 0 54 54" aria-hidden="true">
                    <circle className="track" cx="27" cy="27" r="22" />
                    <circle
                      className="arc"
                      cx="27"
                      cy="27"
                      r="22"
                      strokeDasharray={C}
                      strokeDashoffset={donutsReady ? C * (1 - spendRatio) : C}
                    />
                  </svg>
                </div>
              </div>

              <div className="os-kpi-card c2" onPointerMove={handleCardMove}>
                <div className="os-kpi-top">
                  <span className="os-kpi-label">GST &amp; Tax Recorded</span>
                  <span className="os-kpi-pill">Mod-36</span>
                </div>
                <div className="os-kpi-body">
                  <div>
                    <div className="os-kpi-value">₹30,644.08</div>
                    <div className="os-kpi-sub">
                      CGST ₹13,072 · SGST ₹13,072 · IGST ₹4,500
                    </div>
                  </div>
                  <svg className="os-donut" viewBox="0 0 54 54" aria-hidden="true">
                    <circle className="track" cx="27" cy="27" r="22" />
                    <circle
                      className="arc arc-alt"
                      cx="27"
                      cy="27"
                      r="22"
                      strokeDasharray={C}
                      strokeDashoffset={donutsReady ? C * (1 - gstRatio) : C}
                    />
                  </svg>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Deep Espresso About Section */}
        <section id="about" className="os-about">
          <div className="os-wrap">
            <span className="os-pill-cream">About Us</span>

            <div className="os-statement" ref={statementRef}>
              {ABOUT_WORDS_BEFORE.map((word, idx) => (
                <span key={`b-${idx}`} className={`os-stmt-word${idx < litCount ? " lit" : ""}`}>
                  {word}{" "}
                </span>
              ))}
              <span className="os-trio" aria-hidden="true">
                <span>✦</span>
                <span>⬡</span>
                <span>◈</span>
              </span>
              {ABOUT_WORDS_AFTER.map((word, idx) => (
                <span
                  key={`a-${idx}`}
                  className={`os-stmt-word${ABOUT_WORDS_BEFORE.length + idx < litCount ? " lit" : ""}`}
                >
                  {word}{" "}
                </span>
              ))}
            </div>

            <div className="os-stats" ref={statsRef}>
              <div>
                <div className="os-stat-num">{statAccuracy.toFixed(1)}%</div>
                <div className="os-stat-label">Field Exact-Match Accuracy</div>
              </div>
              <div>
                <div className="os-stat-num">{statLatency} ms</div>
                <div className="os-stat-label">Tier 0 Deterministic p50 Latency</div>
              </div>
              <div>
                <div className="os-stat-num">$0</div>
                <div className="os-stat-label">Local Ollama AI Cost per Receipt</div>
              </div>
            </div>

            <div className="os-sheen-panel" ref={sheenRef} onPointerMove={handleSheenMove}>
              <div className="os-sheen-copy">
                <h2>Original proof preserved alongside every parsed number.</h2>
                <p>
                  Never guess a warranty date or hunt through email threads for a GST invoice. Every
                  record stores the immutable original PDF or image next to structured line items,
                  raw OCR text, and repair history.
                </p>
              </div>
              <div className="os-sheen-actions">
                <button type="button" className="os-btn os-btn-cream os-btn-lg" onClick={onGetStarted}>
                  Open your vault <ArrowRight size={16} />
                </button>
                <button type="button" className="os-btn os-btn-outline-cream os-btn-lg" onClick={onSignIn}>
                  Log in
                </button>
              </div>
            </div>
          </div>
        </section>

        {/* Capabilities & Workflow (Warm Cream) */}
        <section id="features" className="os-light-band">
          <div className="os-wrap">
            <div className="os-band-head">
              <div>
                <span className="os-info-label">/ Capabilities /</span>
                <h2>Built for complete ownership records</h2>
              </div>
              <p>
                Everything needed from the day you purchase a device to filing a warranty claim or
                reconciling annual tax invoices.
              </p>
            </div>

            <div className="os-cap-grid">
              <article className="os-cap-card">
                <div className="os-cap-icon"><Camera size={18} /></div>
                <h3>Take Photo or Upload Bills</h3>
                <p>Capture paper receipts with your native camera, desktop live scanner, or upload JPG, PNG, PDF, and email invoices up to 20 MB.</p>
              </article>
              <article className="os-cap-card">
                <div className="os-cap-icon"><FileText size={18} /></div>
                <h3>Bill Format &amp; Original Image</h3>
                <p>Every record preserves the immutable original image or PDF alongside a clean, printable tax-invoice summary and raw OCR text.</p>
              </article>
              <article className="os-cap-card">
                <div className="os-cap-icon"><ShieldCheck size={18} /></div>
                <h3>Warranties &amp; Return Windows</h3>
                <p>Tracks only explicitly documented coverage and return deadlines with countdown alerts — missing terms are never fabricated.</p>
              </article>
              <article className="os-cap-card">
                <div className="os-cap-icon"><Database size={18} /></div>
                <h3>GSTIN &amp; Duplicate Detection</h3>
                <p>Mod-36 GSTIN verification, CGST/SGST/IGST splits, and multi-signal duplicate detection that excludes copies from analytics safely.</p>
              </article>
              <article className="os-cap-card">
                <div className="os-cap-icon"><Sparkles size={18} /></div>
                <h3>SQL-First Purchase Assistant</h3>
                <p>Ask natural-language questions on spend, GST paid, top merchants, or repair costs using parameterized PostgreSQL queries.</p>
              </article>
              <article className="os-cap-card">
                <div className="os-cap-icon"><Lock size={18} /></div>
                <h3>Offline-First Across Devices</h3>
                <p>Web IndexedDB and Flutter SQLite vaults keep receipts accessible offline, syncing idempotently with explicit conflict resolution.</p>
              </article>
            </div>

            <div id="how-it-works" className="os-steps">
              <div className="os-step">
                <span className="os-step-num">01 / CAPTURE</span>
                <h3>Capture or upload</h3>
                <p>Snap a receipt photo on mobile, drop PDFs in the browser, or import <code>.eml</code> invoices. Original bytes are saved immediately with <code>0600</code> permissions.</p>
              </div>
              <div className="os-step">
                <span className="os-step-num">02 / VERIFY</span>
                <h3>Verify structured data</h3>
                <p>Tier 0 rules and Tesseract 5 extract fields first; uncertain scans optionally escalate to local Ollama (<code>qwen2.5:3b</code>) with evidence snippets.</p>
              </div>
              <div className="os-step">
                <span className="os-step-num">03 / TRACK</span>
                <h3>Track lifecycle &amp; claims</h3>
                <p>Link purchase invoices to products, log repair bills, monitor expiring warranties, and export formula-safe CSV or claim packets anytime.</p>
              </div>
            </div>
          </div>
        </section>

        {/* AI Engine & Security (Deep Espresso) */}
        <section id="ai-engine" className="os-dark-band">
          <div className="os-wrap">
            <div className="os-split">
              <div>
                <span className="os-pill-cream">Hybrid AI Engine</span>
                <h2 className="os-dark-title">Deterministic speed first. Local LLM only when needed.</h2>
                <p className="os-dark-lead">
                  Most invoices finish in milliseconds without calling an LLM at all. When messy
                  scans need deeper interpretation, local Ollama handles extraction privately at zero
                  marginal cost.
                </p>
                <ul className="os-check-list">
                  <li><Check size={16} /> Evidence grounding flags unverified AI guesses for manual review</li>
                  <li><Check size={16} /> Singleflight deduplication prevents duplicate LLM calls under races</li>
                  <li><Check size={16} /> SHA-256 extraction cache bypasses repeated document processing</li>
                  <li><Check size={16} /> Optional cloud providers redact emails, phones, cards, and PAN first</li>
                </ul>
              </div>

              <div className="os-tiers">
                <div className="os-tier">
                  <div className="os-tier-head">
                    <strong>Tier 0 · Deterministic + Tesseract 5</strong>
                    <span className="os-tier-badge">PRIMARY · 30 ms</span>
                  </div>
                  <p>Fast-path PDF extraction, image deskewing, GSTIN mod-36 validation, and strict rule checks. Zero API tokens.</p>
                </div>
                <div className="os-tier">
                  <div className="os-tier-head">
                    <strong>Tier 2 · Local Ollama (<code>qwen2.5:3b</code>)</strong>
                    <span className="os-tier-badge">$0.00 / DOC</span>
                  </div>
                  <p>Invoked only below confidence threshold <code>0.72</code> with targeted-field prompts, JSON validation, and circuit-breaker fallback.</p>
                </div>
                <div className="os-tier">
                  <div className="os-tier-head">
                    <strong>Optional · Gemini / OpenAI-Compatible</strong>
                    <span className="os-tier-badge">BRING YOUR KEY</span>
                  </div>
                  <p>Plugs into the same modular provider interface with PII redaction when cloud escalation is explicitly enabled.</p>
                </div>
              </div>
            </div>

            <div id="security" className="os-security-grid">
              <div>
                <span className="os-pill-cream">Security &amp; Privacy</span>
                <h2 className="os-dark-title" style={{ marginBottom: 10 }}>
                  Built for sensitive financial records.
                </h2>
                <p className="os-dark-lead">
                  Every receipt, tax number, and repair record is tenant-isolated and protected with
                  production-grade defaults.
                </p>
              </div>
              <ul className="os-security-items">
                <li>Argon2id password hashing &amp; rotation revocation</li>
                <li>HttpOnly, SameSite=Lax refresh cookies</li>
                <li>Sandboxed CSP headers on file downloads</li>
                <li>Append-only audit logs &amp; JSON/CSV export</li>
                <li>Optional Fernet encryption at rest</li>
                <li>Full cascading account &amp; file erasure</li>
              </ul>
            </div>
          </div>
        </section>
      </main>

      <footer className="os-footer">
        <div className="os-footer-inner">
          <div className="os-footer-brand">
            <span className="os-brand-mark" aria-hidden="true">
              <ShieldCheck size={14} />
            </span>
            <span>SpendGuard AI</span>
          </div>
          <div className="os-footer-links">
            <a href="#about">About</a>
            <a href="#features">Capabilities</a>
            <a href="#ai-engine">AI Engine</a>
            <a href="#security">Security</a>
            <button type="button" onClick={onSignIn}>Log in</button>
            <button type="button" onClick={onGetStarted}>Sign up</button>
          </div>
          <div className="os-footer-note">Personal Purchase Intelligence &amp; Ownership Vault</div>
        </div>
      </footer>
    </div>
  );
}
