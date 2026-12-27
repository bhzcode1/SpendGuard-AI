export interface User {
  id: string;
  email: string;
  full_name: string;
  default_currency: string;
  locale: string;
  notification_prefs: {
    warranty_alert_days?: number[];
    return_alert_days?: number[];
    duplicate_alerts?: boolean;
    processing_alerts?: boolean;
  };
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_at: string;
  user: User;
}

export interface FieldProvenance {
  value: unknown;
  confidence: number;
  source: "ocr_rule" | "local_nlp" | "llm" | "user_verified";
  evidence_snippet?: string | null;
  source_document?: string | null;
  verification_status?: "verified" | "ai_grounded" | "extracted" | "needs_review" | "ungrounded";
  needs_review?: boolean;
}

export interface ReceiptItem {
  id?: string;
  line_index?: number;
  description: string;
  brand?: string | null;
  model_number?: string | null;
  serial_number?: string | null;
  hsn_sac?: string | null;
  quantity: number | string;
  unit_price?: string | number | null;
  tax_rate?: string | number | null;
  tax_amount?: string | number | null;
  line_total?: string | number | null;
}

export interface ReceiptSummary {
  id: string;
  product_id: string | null;
  original_filename: string;
  mime_type: string;
  file_size: number;
  status: string;
  doc_type: string;
  merchant_name: string | null;
  merchant_gstin: string | null;
  gstin_valid: boolean | null;
  invoice_number: string | null;
  purchase_date: string | null;
  currency: string;
  tax_total: string | null;
  total_amount: string | null;
  category: string;
  payment_method: string | null;
  serial_number: string | null;
  warranty_expiry: string | null;
  return_deadline: string | null;
  overall_confidence: number;
  needs_review: boolean;
  is_verified: boolean;
  is_duplicate: boolean;
  duplicate_of_id: string | null;
  processing_method: string | null;
  processing_ms: number | null;
  llm_tokens_used: number;
  sync_version: number;
  created_at: string;
  updated_at: string;
}

export interface ReceiptDetail extends ReceiptSummary {
  file_sha256: string;
  page_count: number;
  subtotal: string | null;
  discount_amount: string | null;
  cgst_amount: string | null;
  sgst_amount: string | null;
  igst_amount: string | null;
  cess_amount: string | null;
  warranty_months: number | null;
  warranty_terms: string | null;
  return_window_days: number | null;
  return_terms: string | null;
  notes: string | null;
  tags: string[];
  duplicate_reason: string | null;
  quality_warnings: string[];
  error_message: string | null;
  raw_text: string | null;
  field_provenance: Record<string, FieldProvenance>;
  validation_issues: { field: string; severity: string; message: string }[];
  llm_cost_usd: string;
  items: ReceiptItem[];
}

export interface ProductEvent {
  id: string;
  product_id: string;
  receipt_id: string | null;
  event_type: string;
  event_date: string;
  title: string;
  provider_name: string | null;
  notes: string | null;
  cost: string | null;
  currency: string;
  created_at: string;
}

export interface Product {
  id: string;
  purchase_receipt_id: string | null;
  name: string;
  brand: string | null;
  model_number: string | null;
  serial_number: string | null;
  category: string;
  purchase_date: string | null;
  purchase_price: string | null;
  currency: string;
  merchant_name: string | null;
  warranty_months: number | null;
  warranty_expiry: string | null;
  warranty_terms: string | null;
  return_deadline: string | null;
  status: string;
  notes: string | null;
  total_repair_cost: string;
  ownership_days: number | null;
  repair_ratio_pct: number | null;
  replacement_insight: string | null;
  sync_version: number;
  created_at: string;
  updated_at: string;
  events?: ProductEvent[];
  linked_receipts?: ReceiptSummary[];
}

export interface IntelligenceResponse {
  question: string;
  intent: string;
  answer: string;
  method: string;
  latency_ms: number;
  tokens_used: number;
  data: Record<string, unknown>;
  citations: {
    entity_type: "receipt" | "product";
    id: string;
    title: string;
    subtitle: string;
    date: string | null;
    amount: string | null;
    currency: string;
  }[];
}

export interface AnalyticsData {
  currency: string;
  summary: {
    total_receipts: number;
    total_products: number;
    total_spend: number;
    total_tax: number;
    cgst_total: number;
    sgst_total: number;
    igst_total: number;
    needs_review_count: number;
    duplicate_count: number;
    verified_count: number;
    active_warranties: number;
    expiring_warranties_30d: number;
    upcoming_returns_14d: number;
  };
  ai_efficiency: {
    avg_processing_ms: number;
    total_llm_tokens: number;
    total_llm_cost_usd: number;
    tier0_only_ratio: number;
  };
  by_category: { category: string; amount: number }[];
  by_merchant: { merchant: string; amount: number; count: number }[];
  monthly_trend: { month: string; amount: number }[];
}

export interface AppNotification {
  id: string;
  kind: string;
  severity: "info" | "warning" | "critical";
  title: string;
  message: string;
  entity_type: string | null;
  entity_id: string | null;
  is_read: boolean;
  created_at: string;
}

export interface SyncConflict {
  id: string;
  entity_type: string;
  entity_id: string;
  base_version: number;
  server_version: number;
  client_payload: Record<string, unknown>;
  server_snapshot: Record<string, unknown>;
  resolution: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface AuditLogEntry {
  id: string;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  ip_address: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface AIStatus {
  tier0_deterministic: { status: string; ocr_enabled: boolean };
  tier2_escalation_threshold: number;
  tier2_provider: {
    provider: string;
    configured: boolean;
    reachable: boolean;
    model: string | null;
    model_available: boolean | null;
    available_models: string[];
    detail: string;
  };
}

export interface OwnershipCostResponse {
  currency: string;
  portfolio: {
    product_count: number;
    total_purchase_value: number;
    total_repair_spend: number;
    total_cost_of_ownership: number;
  };
  products: {
    product_id: string;
    name: string;
    brand: string | null;
    category: string;
    currency: string;
    purchase_date: string | null;
    purchase_price: number;
    total_repair_cost: number;
    total_cost_of_ownership: number;
    ownership_days: number | null;
    ownership_months: number | null;
    cost_per_month: number | null;
    repair_ratio_pct: number | null;
    warranty_expiry: string | null;
    warranty_days_left: number | null;
    linked_documents: number;
    lifecycle_events: number;
  }[];
}
