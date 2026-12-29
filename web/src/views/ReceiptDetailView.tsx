import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  FileText,
  Printer,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { api, formatBytes, formatMoney } from "../api";
import { offlineStore } from "../offline";
import type { Product, ReceiptDetail } from "../types";

export function ReceiptDetailView({
  receiptId,
  products,
  onBack,
  onChanged,
  onNotify,
}: {
  receiptId: string;
  products: Product[];
  onBack: () => void;
  onChanged: () => void;
  onNotify: (msg: string) => void;
}) {
  const [receipt, setReceipt] = useState<ReceiptDetail | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [docTab, setDocTab] = useState<"original" | "formatted" | "raw">("original");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let url: string | null = null;
    (async () => {
      try {
        const d = await api.getReceipt(receiptId);
        if (!active) return;
        setReceipt(d);
        setForm({
          merchant_name: d.merchant_name || "",
          merchant_gstin: d.merchant_gstin || "",
          invoice_number: d.invoice_number || "",
          purchase_date: d.purchase_date || "",
          total_amount: d.total_amount || "",
          subtotal: d.subtotal || "",
          tax_total: d.tax_total || "",
          cgst_amount: d.cgst_amount || "",
          sgst_amount: d.sgst_amount || "",
          igst_amount: d.igst_amount || "",
          category: d.category || "Other",
          doc_type: d.doc_type || "purchase",
          payment_method: d.payment_method || "",
          serial_number: d.serial_number || "",
          warranty_expiry: d.warranty_expiry || "",
          return_deadline: d.return_deadline || "",
          product_id: d.product_id || "",
          notes: d.notes || "",
        });
        if (d.mime_type.startsWith("image/") || d.mime_type === "application/pdf") {
          url = await api.fetchReceiptBlobUrl(d.id, true);
          if (active) setPreviewUrl(url);
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Failed to load receipt.");
      }
    })();
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [receiptId]);

  async function save(markVerified = false) {
    if (!receipt) return;
    setBusy(true);
    setError(null);
    try {
      const payload: Record<string, unknown> = {
        base_version: receipt.sync_version,
        merchant_name: form.merchant_name || null,
        merchant_gstin: form.merchant_gstin || null,
        invoice_number: form.invoice_number || null,
        purchase_date: form.purchase_date || null,
        total_amount: form.total_amount || null,
        subtotal: form.subtotal || null,
        tax_total: form.tax_total || null,
        cgst_amount: form.cgst_amount || null,
        sgst_amount: form.sgst_amount || null,
        igst_amount: form.igst_amount || null,
        category: form.category || "Other",
        doc_type: form.doc_type || "purchase",
        payment_method: form.payment_method || null,
        serial_number: form.serial_number || null,
        warranty_expiry: form.warranty_expiry || null,
        return_deadline: form.return_deadline || null,
        product_id: form.product_id || null,
        notes: form.notes || null,
      };
      if (markVerified) payload.is_verified = true;
      if (!navigator.onLine) {
        await offlineStore.enqueueMutation({
          client_mutation_id: `edit-${receipt.id}-${Date.now()}`,
          entity_type: "receipt",
          entity_id: receipt.id,
          operation: "upsert",
          base_version: receipt.sync_version,
          payload,
          created_at: new Date().toISOString(),
        });
        onNotify("Offline — edit queued safely and will sync on reconnect.");
        setBusy(false);
        return;
      }
      const updated = await api.updateReceipt(receipt.id, payload);
      setReceipt(updated);
      onChanged();
      onNotify(markVerified ? "Receipt verified and saved." : "Changes saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }

  async function reprocess() {
    if (!receipt) return;
    setBusy(true);
    try {
      const updated = await api.reprocessReceipt(receipt.id);
      setReceipt(updated);
      onChanged();
      onNotify("Document reprocessed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reprocess failed.");
    } finally {
      setBusy(false);
    }
  }

  async function createProductFromReceipt() {
    if (!receipt) return;
    const name = prompt("Product name for lifecycle tracking:", receipt.items[0]?.description || receipt.merchant_name || "New Product");
    if (!name) return;
    try {
      await api.createProduct({
        name,
        category: receipt.category,
        purchase_receipt_id: receipt.id,
        purchase_date: receipt.purchase_date,
        purchase_price: receipt.total_amount,
        merchant_name: receipt.merchant_name,
        serial_number: receipt.serial_number,
        warranty_expiry: receipt.warranty_expiry,
        return_deadline: receipt.return_deadline,
      });
      onChanged();
      onNotify(`Created product "${name}" linked to this invoice.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create product.");
    }
  }

  async function downloadOriginal() {
    if (!receipt) return;
    const url = await api.fetchReceiptBlobUrl(receipt.id, false);
    const a = document.createElement("a");
    a.href = url;
    a.download = receipt.original_filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function remove() {
    if (!receipt || !confirm("Delete this receipt from your vault?")) return;
    await api.deleteReceipt(receipt.id);
    onChanged();
    onNotify("Receipt deleted.");
    onBack();
  }

  function provenanceTag(field: string) {
    const p = receipt?.field_provenance?.[field];
    if (!p) return null;
    const tip = [
      p.source_document ? `Source: ${p.source_document}` : null,
      p.verification_status ? `Status: ${p.verification_status}` : null,
      p.evidence_snippet ? `Evidence: "${p.evidence_snippet}"` : null,
    ]
      .filter(Boolean)
      .join(" | ");
    if (p.source === "user_verified") return <span className="badge badge-green" title={tip}>Verified</span>;
    const pct = Math.round(p.confidence * 100);
    const label = p.verification_status === "ungrounded" ? `Unverified ${pct}%` : `AI ${pct}%`;
    return (
      <span className={`badge ${pct >= 80 && p.verification_status !== "ungrounded" ? "badge-blue" : "badge-amber"}`} title={tip}>
        {label}
      </span>
    );
  }

  if (!receipt) {
    return (
      <div className="card">
        {error ? <div className="alert-banner error">{error}</div> : <p className="card-sub">Loading receipt...</p>}
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="page-header" style={{ marginBottom: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onBack}>
            <ArrowLeft size={15} /> Back
          </button>
          <div>
            <h1 style={{ fontSize: 20 }}>
              {receipt.merchant_name || receipt.original_filename}
              {receipt.is_verified && <span className="badge badge-green" style={{ marginLeft: 10 }}>Verified</span>}
              {receipt.is_duplicate && <span className="badge badge-amber" style={{ marginLeft: 8 }}>Duplicate</span>}
            </h1>
            <p className="mono" style={{ fontSize: 12 }}>
              {receipt.invoice_number || "No invoice #"} · SHA-256 {receipt.file_sha256.slice(0, 12)}… · {formatBytes(receipt.file_size)} · v{receipt.sync_version}
            </p>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={downloadOriginal}>
            <Download size={14} /> Original
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={reprocess} disabled={busy}>
            <RefreshCw size={14} /> Reprocess
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={createProductFromReceipt}>
            Track as Product
          </button>
          <button type="button" className="btn btn-danger btn-sm" onClick={remove}>
            <Trash2 size={14} /> Delete
          </button>
        </div>
      </div>

      {error && <div className="alert-banner error">{error}</div>}
      {receipt.is_duplicate && (
        <div className="alert-banner warning">
          <AlertTriangle size={16} />
          <strong>Duplicate warning:</strong> {receipt.duplicate_reason}. Original invoice was preserved.
        </div>
      )}
      {receipt.quality_warnings.map((w, i) => (
        <div className="alert-banner info" key={i}>{w}</div>
      ))}
      {receipt.validation_issues.map((issue, i) => (
        <div className={`alert-banner ${issue.severity === "error" ? "error" : "warning"}`} key={`val-${i}`}>
          <AlertTriangle size={15} /> {issue.message}
        </div>
      ))}

      <div className="split-detail">
        <div className="stack">
          <div className="card" style={{ padding: 14 }}>
            <div className="card-header" style={{ marginBottom: 10, flexWrap: "wrap", gap: 8 }}>
              <span className="card-title">Bill Format &amp; Original Image</span>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <button
                  type="button"
                  className={`btn btn-sm ${docTab === "original" ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setDocTab("original")}
                >
                  Original ({receipt.mime_type.startsWith("image/") ? "IMG" : receipt.mime_type === "application/pdf" ? "PDF" : "DOC"})
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${docTab === "formatted" ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setDocTab("formatted")}
                >
                  <FileText size={13} /> Bill Format
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${docTab === "raw" ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setDocTab("raw")}
                >
                  Raw Text
                </button>
                {docTab === "formatted" && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => window.print()}>
                    <Printer size={13} /> Print
                  </button>
                )}
              </div>
            </div>

            {docTab === "original" && (
              <div className="doc-preview-box">
                {previewUrl && receipt.mime_type.startsWith("image/") ? (
                  <img src={previewUrl} alt={receipt.original_filename} />
                ) : previewUrl && receipt.mime_type === "application/pdf" ? (
                  <iframe src={previewUrl} title="Invoice PDF preview" />
                ) : (
                  <pre style={{ padding: 16, fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 540, overflow: "auto", width: "100%", margin: 0, fontFamily: "var(--font-mono)" }}>
                    {receipt.raw_text || "No text preview available."}
                  </pre>
                )}
              </div>
            )}

            {docTab === "formatted" && (
              <div
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 10,
                  padding: 18,
                  background: "var(--surface)",
                  fontSize: 13,
                  lineHeight: 1.5,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", borderBottom: "1px solid var(--border)", paddingBottom: 12, marginBottom: 12 }}>
                  <div>
                    <div style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: 0.8, color: "var(--text-muted)" }}>
                      {receipt.doc_type === "repair" ? "Repair / Service Invoice" : "Tax Invoice Summary"}
                    </div>
                    <div style={{ fontSize: 17, fontWeight: 700, marginTop: 2 }}>{receipt.merchant_name || receipt.original_filename}</div>
                    {receipt.merchant_gstin && (
                      <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                        GSTIN: {receipt.merchant_gstin} {receipt.gstin_valid ? "✓" : ""}
                      </div>
                    )}
                  </div>
                  <div style={{ textAlign: "right" }}>
                    <div className="mono" style={{ fontWeight: 600 }}>{receipt.invoice_number || "—"}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{receipt.purchase_date || "Date not recorded"}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{receipt.category}</div>
                  </div>
                </div>

                {receipt.items.length > 0 ? (
                  <div className="table-wrap" style={{ marginBottom: 12 }}>
                    <table className="data-table">
                      <thead>
                        <tr><th>Item</th><th>HSN</th><th>Qty</th><th style={{ textAlign: "right" }}>Amount</th></tr>
                      </thead>
                      <tbody>
                        {receipt.items.map((it, idx) => (
                          <tr key={it.id || idx} style={{ cursor: "default" }}>
                            <td>{it.description}</td>
                            <td className="mono">{it.hsn_sac || "—"}</td>
                            <td className="tabular">{it.quantity}</td>
                            <td className="tabular" style={{ textAlign: "right" }}>{formatMoney(it.line_total, receipt.currency)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 12, fontStyle: "italic" }}>
                    No itemized line items extracted from this document.
                  </div>
                )}

                <div style={{ borderTop: "1px dashed var(--border)", paddingTop: 10, display: "grid", gap: 4, maxWidth: 260, marginLeft: "auto" }}>
                  {receipt.subtotal && (
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                      <span style={{ color: "var(--text-muted)" }}>Subtotal</span>
                      <span className="tabular">{formatMoney(receipt.subtotal, receipt.currency)}</span>
                    </div>
                  )}
                  {receipt.cgst_amount && (
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                      <span style={{ color: "var(--text-muted)" }}>CGST</span>
                      <span className="tabular">{formatMoney(receipt.cgst_amount, receipt.currency)}</span>
                    </div>
                  )}
                  {receipt.sgst_amount && (
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                      <span style={{ color: "var(--text-muted)" }}>SGST</span>
                      <span className="tabular">{formatMoney(receipt.sgst_amount, receipt.currency)}</span>
                    </div>
                  )}
                  {receipt.igst_amount && (
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                      <span style={{ color: "var(--text-muted)" }}>IGST</span>
                      <span className="tabular">{formatMoney(receipt.igst_amount, receipt.currency)}</span>
                    </div>
                  )}
                  {receipt.tax_total && !receipt.cgst_amount && !receipt.igst_amount && (
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                      <span style={{ color: "var(--text-muted)" }}>Tax / GST</span>
                      <span className="tabular">{formatMoney(receipt.tax_total, receipt.currency)}</span>
                    </div>
                  )}
                  <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700, fontSize: 15, borderTop: "1px solid var(--border)", paddingTop: 6, marginTop: 4 }}>
                    <span>Grand Total</span>
                    <span className="tabular">{formatMoney(receipt.total_amount, receipt.currency)}</span>
                  </div>
                </div>

                <div style={{ marginTop: 14, paddingTop: 10, borderTop: "1px solid var(--border)", fontSize: 12, color: "var(--text-muted)", display: "flex", flexWrap: "wrap", gap: 14 }}>
                  <span>Payment: {receipt.payment_method || "Not recorded"}</span>
                  <span>Serial: {receipt.serial_number || "—"}</span>
                  <span>Warranty: {receipt.warranty_expiry || "Not documented"}</span>
                  <span>Return by: {receipt.return_deadline || "Not documented"}</span>
                </div>
              </div>
            )}

            {docTab === "raw" && (
              <div className="doc-preview-box">
                <pre style={{ padding: 16, fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 540, overflow: "auto", width: "100%", margin: 0, fontFamily: "var(--font-mono)" }}>
                  {receipt.raw_text || "No OCR text extracted."}
                </pre>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-header">
              <span className="card-title">Processing telemetry</span>
              <span className="badge badge-neutral">{receipt.processing_method || "manual"}</span>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10, fontSize: 12.5 }}>
              <div><div className="card-sub">Latency</div><strong className="tabular">{receipt.processing_ms ?? 0} ms</strong></div>
              <div><div className="card-sub">Confidence</div><strong className="tabular">{Math.round(receipt.overall_confidence * 100)}%</strong></div>
              <div><div className="card-sub">LLM Tokens</div><strong className="tabular">{receipt.llm_tokens_used}</strong></div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <span className="card-title">Extracted &amp; Verified Fields</span>
            <span className="card-sub">Missing fields stay blank — never fabricated</span>
          </div>

          <div className="form-row">
            <div className="field">
              <label style={{ display: "flex", justifyContent: "space-between" }}>Merchant {provenanceTag("merchant_name")}</label>
              <input className="input" value={form.merchant_name || ""} onChange={(e) => setForm({ ...form, merchant_name: e.target.value })} />
            </div>
            <div className="field">
              <label style={{ display: "flex", justifyContent: "space-between" }}>Invoice number {provenanceTag("invoice_number")}</label>
              <input className="input mono" value={form.invoice_number || ""} onChange={(e) => setForm({ ...form, invoice_number: e.target.value })} />
            </div>
          </div>

          <div className="form-row">
            <div className="field">
              <label style={{ display: "flex", justifyContent: "space-between" }}>
                GSTIN
                {receipt.gstin_valid === true ? <span className="badge badge-green">Mod-36 valid</span> : receipt.gstin_valid === false ? <span className="badge badge-red">Checksum failed</span> : null}
              </label>
              <input className="input mono" value={form.merchant_gstin || ""} onChange={(e) => setForm({ ...form, merchant_gstin: e.target.value })} />
            </div>
            <div className="field">
              <label style={{ display: "flex", justifyContent: "space-between" }}>Purchase date {provenanceTag("purchase_date")}</label>
              <input className="input" type="date" value={form.purchase_date || ""} onChange={(e) => setForm({ ...form, purchase_date: e.target.value })} />
            </div>
          </div>

          <div className="form-row-3">
            <div className="field">
              <label>Subtotal</label>
              <input className="input tabular" type="number" step="0.01" value={form.subtotal || ""} onChange={(e) => setForm({ ...form, subtotal: e.target.value })} />
            </div>
            <div className="field">
              <label>Tax / GST total</label>
              <input className="input tabular" type="number" step="0.01" value={form.tax_total || ""} onChange={(e) => setForm({ ...form, tax_total: e.target.value })} />
            </div>
            <div className="field">
              <label style={{ display: "flex", justifyContent: "space-between" }}>Total {provenanceTag("total_amount")}</label>
              <input className="input tabular" type="number" step="0.01" value={form.total_amount || ""} onChange={(e) => setForm({ ...form, total_amount: e.target.value })} />
            </div>
          </div>

          <div className="form-row-3">
            <div className="field">
              <label>CGST</label>
              <input className="input tabular" type="number" step="0.01" value={form.cgst_amount || ""} onChange={(e) => setForm({ ...form, cgst_amount: e.target.value })} />
            </div>
            <div className="field">
              <label>SGST</label>
              <input className="input tabular" type="number" step="0.01" value={form.sgst_amount || ""} onChange={(e) => setForm({ ...form, sgst_amount: e.target.value })} />
            </div>
            <div className="field">
              <label>IGST</label>
              <input className="input tabular" type="number" step="0.01" value={form.igst_amount || ""} onChange={(e) => setForm({ ...form, igst_amount: e.target.value })} />
            </div>
          </div>

          <div className="form-row">
            <div className="field">
              <label>Category</label>
              <select className="select" value={form.category || "Other"} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {["Electronics", "Appliances", "Repairs & Service", "Furniture & Home", "Groceries & Dining", "Apparel & Footwear", "Travel & Transport", "Health & Pharmacy", "Software & Subscriptions", "Other"].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>Serial number / IMEI</label>
              <input className="input mono" value={form.serial_number || ""} onChange={(e) => setForm({ ...form, serial_number: e.target.value })} />
            </div>
          </div>

          <div className="form-row">
            <div className="field">
              <label>Warranty expiry</label>
              <input className="input" type="date" value={form.warranty_expiry || ""} onChange={(e) => setForm({ ...form, warranty_expiry: e.target.value })} />
            </div>
            <div className="field">
              <label>Return deadline</label>
              <input className="input" type="date" value={form.return_deadline || ""} onChange={(e) => setForm({ ...form, return_deadline: e.target.value })} />
            </div>
          </div>

          <div className="form-row">
            <div className="field">
              <label>Payment method</label>
              <input className="input" value={form.payment_method || ""} onChange={(e) => setForm({ ...form, payment_method: e.target.value })} />
            </div>
            <div className="field">
              <label>Linked product</label>
              <select className="select" value={form.product_id || ""} onChange={(e) => setForm({ ...form, product_id: e.target.value })}>
                <option value="">Not linked</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="field">
            <label>Notes</label>
            <textarea className="textarea" value={form.notes || ""} onChange={(e) => setForm({ ...form, notes: e.target.value })} placeholder="Add claim instructions, store contact, or personal notes..." />
          </div>

          <div style={{ display: "flex", gap: 10, justifyContent: "flex-end" }}>
            <button type="button" className="btn btn-secondary" onClick={() => save(false)} disabled={busy}>
              Save changes
            </button>
            <button type="button" className="btn btn-primary" onClick={() => save(true)} disabled={busy}>
              <ShieldCheck size={15} /> Verify &amp; Save
            </button>
          </div>

          {receipt.items.length > 0 && (
            <div style={{ marginTop: 22, borderTop: "1px solid var(--border)", paddingTop: 16 }}>
              <div className="card-title" style={{ marginBottom: 10 }}>Extracted line items</div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr><th>Description</th><th>HSN</th><th>Qty</th><th style={{ textAlign: "right" }}>Total</th></tr>
                  </thead>
                  <tbody>
                    {receipt.items.map((it, idx) => (
                      <tr key={it.id || idx} style={{ cursor: "default" }}>
                        <td>{it.description}</td>
                        <td className="mono">{it.hsn_sac || "—"}</td>
                        <td className="tabular">{it.quantity}</td>
                        <td className="tabular" style={{ textAlign: "right" }}>{formatMoney(it.line_total, receipt.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>

      <div style={{ display: "none" }}><CheckCircle2 /></div>
    </div>
  );
}
