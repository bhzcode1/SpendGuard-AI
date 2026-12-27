import { useState, type FormEvent } from "react";
import { Download, Package, Plus, Wrench, X } from "lucide-react";
import { api, daysUntil, formatMoney } from "../api";
import type { Product } from "../types";

export function ProductsView({
  products,
  onReload,
  onOpenReceipt,
  onNotify,
}: {
  products: Product[];
  onReload: () => void;
  onOpenReceipt: (id: string) => void;
  onNotify: (msg: string) => void;
}) {
  const [selected, setSelected] = useState<Product | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showEvent, setShowEvent] = useState(false);
  const [claimPacket, setClaimPacket] = useState<Record<string, unknown> | null>(null);
  const [newProd, setNewProd] = useState({ name: "", brand: "", model_number: "", serial_number: "", category: "Electronics", purchase_date: "", purchase_price: "", warranty_expiry: "", merchant_name: "" });
  const [newEv, setNewEv] = useState({ event_type: "repair", event_date: new Date().toISOString().slice(0, 10), title: "", provider_name: "", cost: "", notes: "" });

  async function openProduct(p: Product) {
    const full = await api.getProduct(p.id);
    setSelected(full);
  }

  async function createProduct(e: FormEvent) {
    e.preventDefault();
    await api.createProduct({
      name: newProd.name,
      brand: newProd.brand || null,
      model_number: newProd.model_number || null,
      serial_number: newProd.serial_number || null,
      category: newProd.category,
      purchase_date: newProd.purchase_date || null,
      purchase_price: newProd.purchase_price || null,
      warranty_expiry: newProd.warranty_expiry || null,
      merchant_name: newProd.merchant_name || null,
    });
    setShowCreate(false);
    setNewProd({ name: "", brand: "", model_number: "", serial_number: "", category: "Electronics", purchase_date: "", purchase_price: "", warranty_expiry: "", merchant_name: "" });
    onReload();
    onNotify("Product added to ownership vault.");
  }

  async function addEvent(e: FormEvent) {
    e.preventDefault();
    if (!selected) return;
    await api.addProductEvent(selected.id, {
      event_type: newEv.event_type,
      event_date: newEv.event_date,
      title: newEv.title,
      provider_name: newEv.provider_name || null,
      cost: newEv.cost || null,
      notes: newEv.notes || null,
    });
    setShowEvent(false);
    setNewEv({ event_type: "repair", event_date: new Date().toISOString().slice(0, 10), title: "", provider_name: "", cost: "", notes: "" });
    const full = await api.getProduct(selected.id);
    setSelected(full);
    onReload();
    onNotify("Lifecycle event recorded.");
  }

  async function openClaimPacket() {
    if (!selected) return;
    const packet = await api.getClaimPacket(selected.id);
    setClaimPacket(packet);
  }

  function downloadPacketJson() {
    if (!claimPacket || !selected) return;
    const blob = new Blob([JSON.stringify(claimPacket, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `claim-packet-${selected.name.toLowerCase().replace(/\s+/g, "-")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Product Lifecycle Vault</h1>
          <p>Ownership timelines, serial numbers, warranties, repair expenses, and one-click claim packets.</p>
        </div>
        <button id="add-product-btn" type="button" className="btn btn-primary" onClick={() => setShowCreate(true)}>
          <Plus size={15} /> Add Product
        </button>
      </div>

      {products.length === 0 ? (
        <div className="card empty-state">
          <Package size={32} style={{ color: "var(--text-muted)", marginBottom: 10 }} />
          <h3>No tracked products yet</h3>
          <p>Create a product manually or open any receipt and click “Track as Product” to start a full ownership &amp; repair history.</p>
          <button type="button" className="btn btn-primary" onClick={() => setShowCreate(true)}>Add your first product</button>
        </div>
      ) : (
        <div className="grid-asymmetric">
          <div className="stack" style={{ gap: 10 }}>
            {products.map((p) => {
              const wDays = daysUntil(p.warranty_expiry);
              return (
                <div
                  key={p.id}
                  className="card"
                  onClick={() => openProduct(p)}
                  style={{
                    cursor: "pointer",
                    borderColor: selected?.id === p.id ? "var(--primary)" : undefined,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 15 }}>{p.name}</div>
                      <div className="card-sub">
                        {[p.brand, p.model_number, p.merchant_name].filter(Boolean).join(" · ") || p.category}
                      </div>
                      {p.serial_number && <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 4 }}>S/N: {p.serial_number}</div>}
                    </div>
                    <div style={{ textAlign: "right" }}>
                      <div className="tabular" style={{ fontWeight: 700 }}>{formatMoney(p.purchase_price, p.currency)}</div>
                      {wDays !== null ? (
                        <span className={`badge ${wDays < 0 ? "badge-neutral" : wDays <= 30 ? "badge-amber" : "badge-green"}`} style={{ marginTop: 6 }}>
                          {wDays < 0 ? "Warranty expired" : `${wDays}d warranty left`}
                        </span>
                      ) : (
                        <span className="badge badge-neutral" style={{ marginTop: 6 }}>No warranty recorded</span>
                      )}
                    </div>
                  </div>
                  {Number(p.total_repair_cost) > 0 && (
                    <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--text-secondary)", display: "flex", alignItems: "center", gap: 6 }}>
                      <Wrench size={13} /> Repair &amp; service spend: <strong className="tabular">{formatMoney(p.total_repair_cost, p.currency)}</strong>
                      {p.repair_ratio_pct !== null && <span>({p.repair_ratio_pct}% of purchase price)</span>}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div className="card">
            {!selected ? (
              <div className="empty-state" style={{ padding: "48px 16px" }}>
                <p>Select a product to inspect its ownership timeline, repairs, linked invoices, and claim packet.</p>
              </div>
            ) : (
              <div className="stack">
                <div className="card-header" style={{ marginBottom: 4, flexWrap: "wrap", alignItems: "flex-start" }}>
                  <div>
                    <h2 style={{ fontSize: 18 }}>{selected.name}</h2>
                    <div className="card-sub">
                      {selected.ownership_days !== null ? `Owned ${selected.ownership_days} days` : "Ownership date not set"}
                      {selected.serial_number ? ` · S/N ${selected.serial_number}` : ""}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={openClaimPacket}>
                      Claim Packet
                    </button>
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => setShowEvent(true)}>
                      <Plus size={13} /> Log Repair / Event
                    </button>
                  </div>
                </div>

                {selected.replacement_insight && (
                  <div className="alert-banner warning" style={{ marginBottom: 0 }}>
                    {selected.replacement_insight}
                  </div>
                )}

                <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10, padding: "12px 0", borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)" }}>
                  <div><div className="card-sub">Purchase Price</div><strong className="tabular">{formatMoney(selected.purchase_price, selected.currency)}</strong></div>
                  <div><div className="card-sub">Repair Total</div><strong className="tabular">{formatMoney(selected.total_repair_cost, selected.currency)}</strong></div>
                  <div><div className="card-sub">Warranty Ends</div><strong>{selected.warranty_expiry || "Undocumented"}</strong></div>
                </div>

                <div>
                  <div className="card-title" style={{ marginBottom: 12 }}>Lifecycle Timeline</div>
                  <div className="timeline">
                    {(selected.events || []).map((ev) => (
                      <div className="timeline-item" key={ev.id}>
                        <div className={`timeline-dot ${ev.event_type === "repair" || ev.event_type === "service" ? "repair" : ""}`} />
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                          <strong>{ev.title}</strong>
                          <span className="tabular" style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                            {ev.cost ? formatMoney(ev.cost, ev.currency) : ""}
                          </span>
                        </div>
                        <div className="card-sub">
                          {ev.event_date} · {ev.event_type}
                          {ev.provider_name ? ` · ${ev.provider_name}` : ""}
                        </div>
                        {ev.notes && <p style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 3 }}>{ev.notes}</p>}
                      </div>
                    ))}
                    {(!selected.events || selected.events.length === 0) && (
                      <p className="card-sub">No events recorded yet.</p>
                    )}
                  </div>
                </div>

                {selected.linked_receipts && selected.linked_receipts.length > 0 && (
                  <div style={{ borderTop: "1px solid var(--border)", paddingTop: 12 }}>
                    <div className="card-title" style={{ marginBottom: 8 }}>Linked Invoices</div>
                    <div className="stack" style={{ gap: 8 }}>
                      {selected.linked_receipts.map((r) => (
                        <button
                          key={r.id}
                          type="button"
                          className="btn btn-secondary btn-sm"
                          style={{ justifyContent: "space-between" }}
                          onClick={() => onOpenReceipt(r.id)}
                        >
                          <span>{r.merchant_name || r.original_filename} ({r.doc_type})</span>
                          <span className="tabular">{formatMoney(r.total_amount, r.currency)}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {showCreate && (
        <div className="modal-backdrop">
          <div className="modal">
            <div className="card-header">
              <h3>Add Owned Product</h3>
              <button type="button" className="btn btn-ghost" onClick={() => setShowCreate(false)}><X size={18} /></button>
            </div>
            <form onSubmit={createProduct}>
              <div className="field"><label>Product name</label><input className="input" required value={newProd.name} onChange={(e) => setNewProd({ ...newProd, name: e.target.value })} placeholder="MacBook Air M3" /></div>
              <div className="form-row">
                <div className="field"><label>Brand</label><input className="input" value={newProd.brand} onChange={(e) => setNewProd({ ...newProd, brand: e.target.value })} /></div>
                <div className="field"><label>Model number</label><input className="input" value={newProd.model_number} onChange={(e) => setNewProd({ ...newProd, model_number: e.target.value })} /></div>
              </div>
              <div className="form-row">
                <div className="field"><label>Serial number</label><input className="input mono" value={newProd.serial_number} onChange={(e) => setNewProd({ ...newProd, serial_number: e.target.value })} /></div>
                <div className="field"><label>Merchant</label><input className="input" value={newProd.merchant_name} onChange={(e) => setNewProd({ ...newProd, merchant_name: e.target.value })} /></div>
              </div>
              <div className="form-row-3">
                <div className="field"><label>Purchase date</label><input className="input" type="date" value={newProd.purchase_date} onChange={(e) => setNewProd({ ...newProd, purchase_date: e.target.value })} /></div>
                <div className="field"><label>Price</label><input className="input" type="number" step="0.01" value={newProd.purchase_price} onChange={(e) => setNewProd({ ...newProd, purchase_price: e.target.value })} /></div>
                <div className="field"><label>Warranty expiry</label><input className="input" type="date" value={newProd.warranty_expiry} onChange={(e) => setNewProd({ ...newProd, warranty_expiry: e.target.value })} /></div>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowCreate(false)}>Cancel</button>
                <button type="submit" className="btn btn-primary">Save Product</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {showEvent && selected && (
        <div className="modal-backdrop">
          <div className="modal">
            <div className="card-header">
              <h3>Log Lifecycle Event — {selected.name}</h3>
              <button type="button" className="btn btn-ghost" onClick={() => setShowEvent(false)}><X size={18} /></button>
            </div>
            <form onSubmit={addEvent}>
              <div className="form-row">
                <div className="field">
                  <label>Type</label>
                  <select className="select" value={newEv.event_type} onChange={(e) => setNewEv({ ...newEv, event_type: e.target.value })}>
                    <option value="repair">Repair</option>
                    <option value="service">Service / Maintenance</option>
                    <option value="warranty_extension">Warranty extension</option>
                    <option value="claim">Warranty claim</option>
                    <option value="note">Note</option>
                  </select>
                </div>
                <div className="field"><label>Date</label><input className="input" type="date" required value={newEv.event_date} onChange={(e) => setNewEv({ ...newEv, event_date: e.target.value })} /></div>
              </div>
              <div className="field"><label>Title</label><input className="input" required value={newEv.title} onChange={(e) => setNewEv({ ...newEv, title: e.target.value })} placeholder="Battery replacement" /></div>
              <div className="form-row">
                <div className="field"><label>Service provider</label><input className="input" value={newEv.provider_name} onChange={(e) => setNewEv({ ...newEv, provider_name: e.target.value })} /></div>
                <div className="field"><label>Cost</label><input className="input" type="number" step="0.01" value={newEv.cost} onChange={(e) => setNewEv({ ...newEv, cost: e.target.value })} /></div>
              </div>
              <div className="field"><label>Notes</label><textarea className="textarea" value={newEv.notes} onChange={(e) => setNewEv({ ...newEv, notes: e.target.value })} /></div>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowEvent(false)}>Cancel</button>
                <button type="submit" className="btn btn-primary">Record Event</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {claimPacket && (
        <div className="modal-backdrop">
          <div className="modal">
            <div className="card-header">
              <h3>Warranty Claim Packet</h3>
              <button type="button" className="btn btn-ghost" onClick={() => setClaimPacket(null)}><X size={18} /></button>
            </div>
            <pre style={{ background: "var(--bg-subtle)", padding: 14, borderRadius: 8, fontSize: 12, maxHeight: 360, overflow: "auto", fontFamily: "var(--font-mono)" }}>
              {JSON.stringify(claimPacket, null, 2)}
            </pre>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 14 }}>
              <button type="button" className="btn btn-secondary" onClick={() => setClaimPacket(null)}>Close</button>
              <button type="button" className="btn btn-primary" onClick={downloadPacketJson}><Download size={14} /> Download JSON</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
