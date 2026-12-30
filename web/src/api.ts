import type {
  AIStatus,
  AnalyticsData,
  AppNotification,
  AuditLogEntry,
  AuthResponse,
  IntelligenceResponse,
  OwnershipCostResponse,
  Product,
  ProductEvent,
  ReceiptDetail,
  ReceiptSummary,
  SyncConflict,
  User,
} from "./types";

export function resolveApiBaseUrl(raw?: string): string {
  const cleaned = (raw ?? "").trim().replace(/\/+$/, "");
  if (!cleaned) return "/api/v1";
  if (cleaned.endsWith("/api/v1")) return cleaned;
  return `${cleaned}/api/v1`;
}

export const API_BASE_URL = resolveApiBaseUrl(import.meta.env.VITE_API_BASE_URL);
const BASE = API_BASE_URL;

// Keep short-lived access token strictly in memory (never in localStorage).
// Long-lived refresh token lives inside an HttpOnly SameSite=Lax server cookie (`sg_refresh`).
let memoryAccessToken: string | null = null;
let externalTokenGetter: (() => Promise<string | null>) | null = null;

export function setExternalTokenGetter(getter: (() => Promise<string | null>) | null) {
  externalTokenGetter = getter;
}

export async function resolveAccessToken(): Promise<string | null> {
  if (externalTokenGetter) {
    try {
      return await externalTokenGetter();
    } catch {
      return null;
    }
  }
  return memoryAccessToken;
}

// Clean up any legacy tokens written by earlier builds
try {
  localStorage.removeItem("sg_access_token");
  localStorage.removeItem("sg_refresh_token");
} catch {
  // ignore in SSR / test environments
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export function getStoredTokens() {
  return { access: memoryAccessToken };
}

export function setStoredTokens(access: string, _refresh?: string) {
  memoryAccessToken = access;
}

export function clearStoredTokens() {
  memoryAccessToken = null;
}

let refreshPromise: Promise<boolean> | null = null;

export async function tryRefresh(): Promise<boolean> {
  if (externalTokenGetter) return false;
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const resp = await fetch(`${BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ device_name: "web" }),
      });
      if (!resp.ok) {
        clearStoredTokens();
        return false;
      }
      const data: AuthResponse = await resp.json();
      setStoredTokens(data.access_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers || {});
  const token = await resolveAccessToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(`${BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (resp.status === 401 && retry && !externalTokenGetter && !path.startsWith("/auth/")) {
    const refreshed = await tryRefresh();
    if (refreshed) return request<T>(path, init, false);
  }
  if (!resp.ok) {
    let payload: unknown = null;
    let msg = `Request failed (${resp.status})`;
    try {
      payload = await resp.json();
      if (payload && typeof payload === "object" && "detail" in payload) {
        const d = (payload as { detail: unknown }).detail;
        msg = typeof d === "string" ? d : JSON.stringify(d);
      }
    } catch {
      // ignore parse failure
    }
    throw new ApiError(resp.status, msg, payload);
  }
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

export const api = {
  // Auth & Account
  register: (payload: { email: string; password: string; full_name: string; default_currency: string }) =>
    request<AuthResponse>("/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>("/auth/login", { method: "POST", body: JSON.stringify({ ...payload, device_name: "web" }) }),
  logout: () => request<void>("/auth/logout", { method: "POST", body: JSON.stringify({}) }),
  me: () => request<User>("/account/me"),
  updateMe: (payload: Partial<User>) =>
    request<User>("/account/me", { method: "PATCH", body: JSON.stringify(payload) }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/account/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),
  exportData: () => request<Record<string, unknown>>("/account/export"),
  deleteAccount: () => request<void>("/account/me", { method: "DELETE" }),
  auditLogs: () => request<AuditLogEntry[]>("/account/audit-logs?limit=40"),

  // Receipts
  listReceipts: (params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") qs.set(k, String(v));
    });
    return request<{ items: ReceiptSummary[]; total: number; page: number; page_size: number }>(
      `/receipts?${qs.toString()}`
    );
  },
  getReceipt: (id: string) => request<ReceiptDetail>(`/receipts/${id}`),
  uploadReceipt: (file: File | Blob, filename: string, docType = "purchase", idempotencyKey?: string) => {
    const fd = new FormData();
    fd.append("file", file, filename);
    fd.append("doc_type", docType);
    if (idempotencyKey) fd.append("idempotency_key", idempotencyKey);
    return request<ReceiptDetail>("/receipts", { method: "POST", body: fd });
  },
  updateReceipt: (id: string, payload: Record<string, unknown>) =>
    request<ReceiptDetail>(`/receipts/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  reprocessReceipt: (id: string) => request<ReceiptDetail>(`/receipts/${id}/reprocess`, { method: "POST" }),
  deleteReceipt: (id: string) => request<void>(`/receipts/${id}`, { method: "DELETE" }),
  fetchReceiptBlobUrl: async (id: string, inline = true): Promise<string> => {
    const token = await resolveAccessToken();
    const resp = await fetch(`${BASE}/receipts/${id}/file?inline=${inline}`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error("Unable to fetch original document");
    const blob = await resp.blob();
    return URL.createObjectURL(blob);
  },
  downloadCsv: async () => {
    const token = await resolveAccessToken();
    const resp = await fetch(`${BASE}/receipts/export/csv`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error("Export failed");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "spendguard-receipts.csv";
    a.click();
    URL.revokeObjectURL(url);
  },

  // Products & Lifecycle
  listProducts: (q?: string) => request<Product[]>(`/products${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  getProduct: (id: string) => request<Product>(`/products/${id}`),
  createProduct: (payload: Record<string, unknown>) =>
    request<Product>("/products", { method: "POST", body: JSON.stringify(payload) }),
  updateProduct: (id: string, payload: Record<string, unknown>) =>
    request<Product>(`/products/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteProduct: (id: string) => request<void>(`/products/${id}`, { method: "DELETE" }),
  addProductEvent: (productId: string, payload: Record<string, unknown>) =>
    request<ProductEvent>(`/products/${productId}/events`, { method: "POST", body: JSON.stringify(payload) }),
  deleteProductEvent: (productId: string, eventId: string) =>
    request<void>(`/products/${productId}/events/${eventId}`, { method: "DELETE" }),
  getClaimPacket: (productId: string) => request<Record<string, unknown>>(`/products/${productId}/claim-packet`),

  // Intelligence & Analytics
  ask: (question: string) =>
    request<IntelligenceResponse>("/intelligence/ask", { method: "POST", body: JSON.stringify({ question }) }),
  analytics: (months = 12) => request<AnalyticsData>(`/intelligence/analytics?months=${months}`),
  ownershipCost: () => request<OwnershipCostResponse>("/intelligence/ownership-cost"),
  aiStatus: () => request<AIStatus>("/intelligence/ai-status"),
  alerts: () =>
    request<{
      warranties_expiring: { id: string; merchant_name: string; warranty_expiry: string; days_left: number; total_amount: number | null; currency: string }[];
      returns_expiring: { id: string; merchant_name: string; return_deadline: string; days_left: number; total_amount: number | null; currency: string }[];
      duplicates: { id: string; duplicate_of_id: string | null; merchant_name: string; reason: string; total_amount: number | null; currency: string }[];
    }>("/intelligence/alerts"),

  // Notifications
  notifications: () => request<AppNotification[]>("/notifications"),
  markNotificationRead: (id: string) => request<AppNotification>(`/notifications/${id}/read`, { method: "POST" }),
  markAllNotificationsRead: () => request<void>("/notifications/read-all", { method: "POST" }),

  // Offline Sync
  syncPull: (since?: string | null) =>
    request<{ server_time: string; receipts: ReceiptSummary[]; products: Product[]; unresolved_conflicts: SyncConflict[] }>(
      `/sync/pull${since ? `?since=${encodeURIComponent(since)}` : ""}`
    ),
  syncPush: (mutations: Record<string, unknown>[]) =>
    request<{ applied: string[]; conflicts: SyncConflict[]; rejected: { client_mutation_id: string; reason: string }[]; server_time: string }>(
      "/sync/push",
      { method: "POST", body: JSON.stringify({ mutations }) }
    ),
  listConflicts: () => request<SyncConflict[]>("/sync/conflicts"),
  resolveConflict: (id: string, resolution: "keep_server" | "keep_client" | "merged", merged_payload?: Record<string, unknown>) =>
    request<SyncConflict>(`/sync/conflicts/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ resolution, merged_payload }),
    }),
};

export function formatMoney(amount: string | number | null | undefined, currency = "INR"): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const num = Number(amount);
  if (Number.isNaN(num)) return "—";
  try {
    return new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", {
      style: "currency",
      currency,
      maximumFractionDigits: num % 1 === 0 ? 0 : 2,
    }).format(num);
  } catch {
    return `${currency} ${num.toFixed(2)}`;
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function daysUntil(isoDate: string | null | undefined): number | null {
  if (!isoDate) return null;
  const target = new Date(isoDate + "T00:00:00");
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((target.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
}
