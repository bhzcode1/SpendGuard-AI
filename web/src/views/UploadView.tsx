import { useRef, useState, type DragEvent } from "react";
import { Camera, CheckCircle2, CloudOff, FileText, Upload, X } from "lucide-react";
import { api, formatBytes, formatMoney } from "../api";
import { offlineStore } from "../offline";
import type { ReceiptDetail } from "../types";

export function UploadView({
  online,
  onUploaded,
  onOpenReceipt,
  onNotify,
}: {
  online: boolean;
  onUploaded: () => void;
  onOpenReceipt: (id: string) => void;
  onNotify: (msg: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const photoInputRef = useRef<HTMLInputElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [drag, setDrag] = useState(false);
  const [docType, setDocType] = useState("purchase");
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<{ name: string; status: "done" | "queued" | "error"; detail?: ReceiptDetail; error?: string }[]>([]);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [stream, setStream] = useState<MediaStream | null>(null);

  async function processFiles(fileList: File[]) {
    if (!fileList.length) return;
    setBusy(true);
    for (const file of fileList) {
      if (!online) {
        const buf = await file.arrayBuffer();
        await offlineStore.enqueueUpload({
          id: crypto.randomUUID(),
          filename: file.name,
          mime_type: file.type || "application/octet-stream",
          doc_type: docType,
          blob: buf,
          created_at: new Date().toISOString(),
          attempts: 0,
        });
        setResults((prev) => [{ name: file.name, status: "queued" }, ...prev]);
        onNotify(`Saved "${file.name}" to offline upload queue.`);
        continue;
      }
      try {
        const idemKey = `web-${file.name}-${file.size}-${Date.now()}`;
        const detail = await api.uploadReceipt(file, file.name, docType, idemKey);
        setResults((prev) => [{ name: file.name, status: "done", detail }, ...prev]);
        onUploaded();
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Upload failed";
        setResults((prev) => [{ name: file.name, status: "error", error: msg }, ...prev]);
      }
    }
    setBusy(false);
  }

  function handleDrop(e: DragEvent) {
    e.preventDefault();
    setDrag(false);
    processFiles(Array.from(e.dataTransfer.files));
  }

  async function openCamera() {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      setStream(s);
      setCameraOpen(true);
      setTimeout(() => {
        if (videoRef.current) videoRef.current.srcObject = s;
      }, 60);
    } catch {
      onNotify("Camera access unavailable or denied. Use file upload instead.");
    }
  }

  function closeCamera() {
    stream?.getTracks().forEach((t) => t.stop());
    setStream(null);
    setCameraOpen(false);
  }

  function capturePhoto() {
    const v = videoRef.current;
    if (!v) return;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth || 1280;
    canvas.height = v.videoHeight || 960;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) return;
        const f = new File([blob], `scan-${Date.now()}.jpg`, { type: "image/jpeg" });
        closeCamera();
        processFiles([f]);
      },
      "image/jpeg",
      0.92
    );
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1>Scan &amp; Upload Receipts</h1>
          <p>JPG, PNG, WEBP, TIFF, PDF, TXT, or EML email invoices (max 20 MB each). Original files are preserved intact.</p>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <select className="select" value={docType} onChange={(e) => setDocType(e.target.value)} aria-label="Document type">
            <option value="purchase">Purchase invoice</option>
            <option value="repair">Repair bill</option>
            <option value="service">Service invoice</option>
            <option value="warranty">Warranty certificate</option>
            <option value="refund">Refund / credit note</option>
          </select>
          <input
            ref={photoInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            style={{ display: "none" }}
            onChange={(e) => {
              if (e.target.files) processFiles(Array.from(e.target.files));
              e.target.value = "";
            }}
          />
          <button
            id="take-photo-btn"
            type="button"
            className="btn btn-primary"
            onClick={() => photoInputRef.current?.click()}
          >
            <Camera size={15} /> Take Photo
          </button>
          <button id="open-camera-btn" type="button" className="btn btn-secondary" onClick={openCamera}>
            <Camera size={15} /> Live Scanner
          </button>
        </div>
      </div>

      {!online && (
        <div className="alert-banner warning">
          <CloudOff size={16} />
          You are offline. Uploaded files are stored safely in IndexedDB and will sync automatically when connectivity returns.
        </div>
      )}

      <div
        id="upload-dropzone"
        className={`dropzone ${drag ? "drag" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept="image/*,.pdf,.eml,.txt"
          style={{ display: "none" }}
          onChange={(e) => {
            if (e.target.files) processFiles(Array.from(e.target.files));
            e.target.value = "";
          }}
        />
        <div className="dropzone-icon">
          <Upload size={22} />
        </div>
        <h3 style={{ fontSize: 16, marginBottom: 6 }}>
          {busy ? "Extracting invoice intelligence..." : "Drop receipts or click to browse"}
        </h3>
        <p style={{ color: "var(--text-secondary)", fontSize: 13 }}>
          Digital PDFs use a fast zero-OCR path. Scanned photos are automatically deskewed, sharpened, and GST-validated.
        </p>
      </div>

      {cameraOpen && (
        <div className="modal-backdrop">
          <div className="modal">
            <div className="card-header">
              <h3>Camera Receipt Scanner</h3>
              <button type="button" className="btn btn-ghost" onClick={closeCamera} aria-label="Close camera">
                <X size={18} />
              </button>
            </div>
            <video ref={videoRef} autoPlay playsInline style={{ width: "100%", borderRadius: 8, background: "#000" }} />
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 14 }}>
              <button type="button" className="btn btn-secondary" onClick={closeCamera}>Cancel</button>
              <button type="button" className="btn btn-primary" onClick={capturePhoto}>
                <Camera size={15} /> Capture &amp; Extract
              </button>
            </div>
          </div>
        </div>
      )}

      {results.length > 0 && (
        <div className="card">
          <div className="card-header">
            <span className="card-title">Recent upload results</span>
          </div>
          <div className="stack" style={{ gap: 10 }}>
            {results.map((r, idx) => (
              <div
                key={`${r.name}-${idx}`}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "12px 14px",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-sm)",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
                  {r.status === "done" ? (
                    <CheckCircle2 size={18} color="var(--primary)" />
                  ) : r.status === "queued" ? (
                    <CloudOff size={18} color="var(--amber)" />
                  ) : (
                    <FileText size={18} color="var(--danger)" />
                  )}
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600 }}>
                      {r.detail?.merchant_name || r.name}
                      {r.detail?.is_duplicate && (
                        <span className="badge badge-amber" style={{ marginLeft: 8 }}>Duplicate flagged</span>
                      )}
                    </div>
                    <div className="card-sub">
                      {r.status === "done" && r.detail
                        ? `${r.detail.processing_method || "processed"} · ${r.detail.processing_ms ?? 0} ms · ${Math.round(r.detail.overall_confidence * 100)}% confidence · ${formatBytes(r.detail.file_size)}`
                        : r.status === "queued"
                        ? "Queued offline — will upload on reconnect"
                        : r.error}
                    </div>
                  </div>
                </div>
                {r.detail && (
                  <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                    <span className="tabular" style={{ fontWeight: 700 }}>
                      {formatMoney(r.detail.total_amount, r.detail.currency)}
                    </span>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => onOpenReceipt(r.detail!.id)}>
                      Inspect
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
