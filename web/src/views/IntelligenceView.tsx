import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Search, Sparkles } from "lucide-react";
import { api, formatMoney } from "../api";
import { HorizontalBreakdown, MonthlySpendChart } from "../components/Charts";
import type { AnalyticsData, IntelligenceResponse, OwnershipCostResponse } from "../types";

const SAMPLE_QUESTIONS = [
  "Where did I buy my laptop?",
  "How much did I spend on electronics this year?",
  "Which products have warranties expiring soon?",
  "Show all purchases from Amazon",
  "How much GST did I pay this year?",
  "Show my top merchants",
  "How much have I spent repairing my laptop?",
  "Show duplicate invoices",
  "Upcoming return deadlines",
];

export function IntelligenceView({
  analytics,
  initialQuestion,
  onConsumeInitialQuestion,
  onOpenReceipt,
  onOpenProduct,
}: {
  analytics: AnalyticsData | null;
  initialQuestion?: string;
  onConsumeInitialQuestion?: () => void;
  onOpenReceipt: (id: string) => void;
  onOpenProduct: () => void;
}) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState<IntelligenceResponse[]>([]);
  const [tco, setTco] = useState<OwnershipCostResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.ownershipCost().then(setTco).catch(() => {});
  }, []);

  async function askQuestion(q: string) {
    const trimmed = q.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      const resp = await api.ask(trimmed);
      setHistory((prev) => [resp, ...prev.slice(0, 7)]);
      setQuestion("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Query failed");
    } finally {
      setBusy(false);
    }
  }

  const consumedRef = useRef(false);
  useEffect(() => {
    if (!consumedRef.current && initialQuestion && initialQuestion.trim()) {
      consumedRef.current = true;
      void askQuestion(initialQuestion);
      onConsumeInitialQuestion?.();
    }
  }, [initialQuestion, onConsumeInitialQuestion]);

  function submit(e: FormEvent) {
    e.preventDefault();
    askQuestion(question);
  }

  const currency = analytics?.currency || "INR";

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Personal Purchase Intelligence</h1>
          <p>Ask natural-language questions answered directly from indexed SQL queries — fast, cited, zero hallucinated numbers.</p>
        </div>
      </div>

      <div className="card">
        <form className="ask-bar" onSubmit={submit}>
          <Search size={17} color="var(--text-muted)" />
          <input
            id="ask-input"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask anything about your purchases, warranties, repairs, or merchants..."
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !question.trim()}>
            <Sparkles size={14} /> {busy ? "Searching..." : "Ask"}
          </button>
        </form>
        <div className="chip-row">
          {SAMPLE_QUESTIONS.map((q) => (
            <button key={q} type="button" className="prompt-chip" onClick={() => askQuestion(q)}>
              {q}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="alert-banner error">{error}</div>}

      {history.map((item, idx) => (
        <div className="card" key={`${item.question}-${idx}`}>
          <div className="card-header" style={{ marginBottom: 8 }}>
            <span style={{ fontWeight: 600 }}>{item.question}</span>
            <span className="badge badge-green">
              {item.method} · {item.latency_ms} ms · {item.tokens_used} tokens
            </span>
          </div>
          <p style={{ whiteSpace: "pre-line", color: "var(--text)", fontSize: 14, lineHeight: 1.6 }}>{item.answer}</p>
          {item.citations.length > 0 && (
            <div style={{ marginTop: 14, display: "grid", gap: 8 }}>
              {item.citations.map((c) => (
                <button
                  key={`${c.entity_type}-${c.id}`}
                  type="button"
                  className="btn btn-secondary btn-sm"
                  style={{ justifyContent: "space-between", textAlign: "left" }}
                  onClick={() => (c.entity_type === "receipt" ? onOpenReceipt(c.id) : onOpenProduct())}
                >
                  <span>
                    <strong>{c.title}</strong> — <span style={{ color: "var(--text-secondary)", fontWeight: 400 }}>{c.subtitle}</span>
                  </span>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                    {c.amount !== null && <span className="tabular">{formatMoney(c.amount, c.currency)}</span>}
                    <ArrowRight size={13} />
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      ))}

      {analytics && (
        <>
          <div className="card">
            <div className="card-header">
              <span className="card-title">Monthly Spending Trend</span>
              <span className="card-sub">
                GST recorded: {formatMoney(analytics.summary.total_tax, currency)} (CGST {formatMoney(analytics.summary.cgst_total, currency)} · SGST {formatMoney(analytics.summary.sgst_total, currency)} · IGST {formatMoney(analytics.summary.igst_total, currency)})
              </span>
            </div>
            <MonthlySpendChart data={analytics.monthly_trend} currency={currency} />
          </div>

          <div className="grid-2">
            <div className="card">
              <div className="card-header"><span className="card-title">Spending by Category</span></div>
              <HorizontalBreakdown items={analytics.by_category} currency={currency} labelKey="category" />
            </div>
            <div className="card">
              <div className="card-header"><span className="card-title">Top Merchants</span></div>
              <HorizontalBreakdown items={analytics.by_merchant} currency={currency} labelKey="merchant" />
            </div>
          </div>

          {tco && tco.products.length > 0 && (
            <div className="card">
              <div className="card-header">
                <span className="card-title">Product Total Cost of Ownership (TCO)</span>
                <span className="card-sub">
                  Portfolio: {formatMoney(tco.portfolio.total_cost_of_ownership, tco.currency)} ({formatMoney(tco.portfolio.total_repair_spend, tco.currency)} repairs)
                </span>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Product</th>
                      <th style={{ textAlign: "right" }}>Purchase</th>
                      <th style={{ textAlign: "right" }}>Repairs</th>
                      <th style={{ textAlign: "right" }}>TCO</th>
                      <th style={{ textAlign: "right" }}>Cost / Mo</th>
                      <th style={{ textAlign: "right" }}>Docs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tco.products.map((p) => (
                      <tr key={p.product_id} onClick={onOpenProduct}>
                        <td>
                          <strong>{p.name}</strong>
                          <div className="card-sub">
                            {p.ownership_days !== null ? `${p.ownership_days}d owned` : p.category}
                            {p.repair_ratio_pct !== null && p.repair_ratio_pct > 0 ? ` · ${p.repair_ratio_pct}% repair ratio` : ""}
                          </div>
                        </td>
                        <td className="tabular" style={{ textAlign: "right" }}>{formatMoney(p.purchase_price, p.currency)}</td>
                        <td className="tabular" style={{ textAlign: "right" }}>{formatMoney(p.total_repair_cost, p.currency)}</td>
                        <td className="tabular" style={{ textAlign: "right", fontWeight: 700 }}>{formatMoney(p.total_cost_of_ownership, p.currency)}</td>
                        <td className="tabular" style={{ textAlign: "right" }}>{p.cost_per_month !== null ? formatMoney(p.cost_per_month, p.currency) : "—"}</td>
                        <td className="tabular" style={{ textAlign: "right" }}>{p.linked_documents}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="card">
            <div className="card-header">
              <span className="card-title">AI Pipeline Efficiency Telemetry</span>
              <span className="badge badge-green">{Math.round(analytics.ai_efficiency.tier0_only_ratio * 100)}% Zero-Token Local</span>
            </div>
            <div className="kpi-grid" style={{ marginBottom: 0 }}>
              <div><div className="card-sub">Avg. Extraction Latency</div><strong className="tabular" style={{ fontSize: 18 }}>{analytics.ai_efficiency.avg_processing_ms} ms</strong></div>
              <div><div className="card-sub">Total LLM Tokens Used</div><strong className="tabular" style={{ fontSize: 18 }}>{analytics.ai_efficiency.total_llm_tokens}</strong></div>
              <div><div className="card-sub">Est. Cloud LLM Cost</div><strong className="tabular" style={{ fontSize: 18 }}>${analytics.ai_efficiency.total_llm_cost_usd.toFixed(6)}</strong></div>
              <div><div className="card-sub">Verified Invoices</div><strong className="tabular" style={{ fontSize: 18 }}>{analytics.summary.verified_count} / {analytics.summary.total_receipts}</strong></div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
