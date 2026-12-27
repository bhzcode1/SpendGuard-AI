"""Pydantic v2 API schemas for SpendGuard AI."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from datetime import date as dt_date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# ---- Auth & Account ----

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=150)
    default_currency: str = Field(default="INR", min_length=3, max_length=3)
    locale: str = Field(default="en-IN", max_length=16)

    @field_validator("default_currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.upper()


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    device_name: str = Field(default="web", max_length=120)


class RefreshRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=20)
    device_name: str = Field(default="web", max_length=120)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class NotificationPrefs(BaseModel):
    warranty_alert_days: list[int] = Field(default_factory=lambda: [30, 7], max_length=6)
    return_alert_days: list[int] = Field(default_factory=lambda: [7, 2], max_length=6)
    duplicate_alerts: bool = True
    processing_alerts: bool = True

    @field_validator("warranty_alert_days", "return_alert_days")
    @classmethod
    def validate_alert_days(cls, values: list[int]) -> list[int]:
        return sorted({d for d in values if 1 <= d <= 365}, reverse=True)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    default_currency: str
    locale: str
    notification_prefs: dict[str, Any]
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    default_currency: str | None = Field(default=None, min_length=3, max_length=3)
    locale: str | None = Field(default=None, max_length=16)
    notification_prefs: NotificationPrefs | None = None


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=128)


# ---- Receipt Items & Receipts ----

class ReceiptItemIn(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    brand: str | None = Field(default=None, max_length=100)
    model_number: str | None = Field(default=None, max_length=100)
    serial_number: str | None = Field(default=None, max_length=120)
    hsn_sac: str | None = Field(default=None, max_length=16)
    quantity: Decimal = Field(default=Decimal("1"), ge=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100)
    tax_amount: Decimal | None = Field(default=None, ge=0)
    line_total: Decimal | None = Field(default=None, ge=0)


class ReceiptItemOut(ReceiptItemIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    line_index: int


class ReceiptSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID | None
    original_filename: str
    mime_type: str
    file_size: int
    status: str
    doc_type: str
    merchant_name: str | None
    merchant_gstin: str | None
    gstin_valid: bool | None
    invoice_number: str | None
    purchase_date: date | None
    currency: str
    tax_total: Decimal | None
    total_amount: Decimal | None
    category: str
    payment_method: str | None
    serial_number: str | None
    warranty_expiry: date | None
    return_deadline: date | None
    overall_confidence: float
    needs_review: bool
    is_verified: bool
    is_duplicate: bool
    duplicate_of_id: uuid.UUID | None
    processing_method: str | None
    processing_ms: int | None
    llm_tokens_used: int
    sync_version: int
    created_at: datetime
    updated_at: datetime


class ReceiptDetailOut(ReceiptSummaryOut):
    file_sha256: str
    page_count: int
    subtotal: Decimal | None
    discount_amount: Decimal | None
    cgst_amount: Decimal | None
    sgst_amount: Decimal | None
    igst_amount: Decimal | None
    cess_amount: Decimal | None
    warranty_months: int | None
    warranty_terms: str | None
    return_window_days: int | None
    return_terms: str | None
    notes: str | None
    tags: list[str]
    duplicate_reason: str | None
    quality_warnings: list[str]
    error_message: str | None
    raw_text: str | None
    field_provenance: dict[str, Any]
    validation_issues: list[dict[str, Any]]
    llm_cost_usd: Decimal
    items: list[ReceiptItemOut] = []


class ReceiptUpdateRequest(BaseModel):
    base_version: int | None = None
    doc_type: Literal["purchase", "repair", "service", "warranty", "refund"] | None = None
    product_id: uuid.UUID | None = None
    merchant_name: str | None = Field(default=None, max_length=160)
    merchant_gstin: str | None = Field(default=None, max_length=20)
    invoice_number: str | None = Field(default=None, max_length=120)
    purchase_date: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    subtotal: Decimal | None = Field(default=None, ge=0)
    discount_amount: Decimal | None = Field(default=None, ge=0)
    cgst_amount: Decimal | None = Field(default=None, ge=0)
    sgst_amount: Decimal | None = Field(default=None, ge=0)
    igst_amount: Decimal | None = Field(default=None, ge=0)
    cess_amount: Decimal | None = Field(default=None, ge=0)
    tax_total: Decimal | None = Field(default=None, ge=0)
    total_amount: Decimal | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, max_length=64)
    payment_method: str | None = Field(default=None, max_length=64)
    serial_number: str | None = Field(default=None, max_length=120)
    warranty_months: int | None = Field(default=None, ge=0, le=240)
    warranty_expiry: date | None = None
    warranty_terms: str | None = None
    return_window_days: int | None = Field(default=None, ge=0, le=365)
    return_deadline: date | None = None
    return_terms: str | None = None
    notes: str | None = None
    tags: list[str] | None = None
    is_verified: bool | None = None
    items: list[ReceiptItemIn] | None = None


class PaginatedReceiptsOut(BaseModel):
    items: list[ReceiptSummaryOut]
    total: int
    page: int
    page_size: int


# ---- Products & Lifecycle ----

class ProductCreateRequest(BaseModel):
    id: uuid.UUID | None = None
    purchase_receipt_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    serial_number: str | None = Field(default=None, max_length=120)
    category: str = Field(default="Electronics", max_length=64)
    purchase_date: date | None = None
    purchase_price: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    merchant_name: str | None = Field(default=None, max_length=160)
    warranty_months: int | None = Field(default=None, ge=0, le=240)
    warranty_expiry: date | None = None
    warranty_terms: str | None = None
    return_deadline: date | None = None
    status: Literal["active", "in_repair", "sold", "replaced", "discarded"] = "active"
    notes: str | None = None


class ProductUpdateRequest(BaseModel):
    base_version: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    serial_number: str | None = Field(default=None, max_length=120)
    category: str | None = Field(default=None, max_length=64)
    purchase_date: date | None = None
    purchase_price: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    merchant_name: str | None = Field(default=None, max_length=160)
    warranty_months: int | None = Field(default=None, ge=0, le=240)
    warranty_expiry: date | None = None
    warranty_terms: str | None = None
    return_deadline: date | None = None
    status: Literal["active", "in_repair", "sold", "replaced", "discarded"] | None = None
    notes: str | None = None


class ProductEventCreateRequest(BaseModel):
    event_type: Literal["purchase", "repair", "service", "warranty_extension", "claim", "note"]
    event_date: date
    title: str = Field(min_length=1, max_length=200)
    provider_name: str | None = Field(default=None, max_length=160)
    notes: str | None = None
    cost: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    receipt_id: uuid.UUID | None = None


class ProductEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    receipt_id: uuid.UUID | None
    event_type: str
    event_date: date
    title: str
    provider_name: str | None
    notes: str | None
    cost: Decimal | None
    currency: str
    created_at: datetime


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    purchase_receipt_id: uuid.UUID | None
    name: str
    brand: str | None
    model_number: str | None
    serial_number: str | None
    category: str
    purchase_date: date | None
    purchase_price: Decimal | None
    currency: str
    merchant_name: str | None
    warranty_months: int | None
    warranty_expiry: date | None
    warranty_terms: str | None
    return_deadline: date | None
    status: str
    notes: str | None
    total_repair_cost: Decimal
    ownership_days: int | None = None
    repair_ratio_pct: float | None = None
    replacement_insight: str | None = None
    sync_version: int
    created_at: datetime
    updated_at: datetime


class ProductDetailOut(ProductOut):
    events: list[ProductEventOut] = []
    linked_receipts: list[ReceiptSummaryOut] = []


# ---- Intelligence & Analytics ----

class IntelligenceQueryRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class IntelligenceCitation(BaseModel):
    entity_type: Literal["receipt", "product"]
    id: uuid.UUID
    title: str
    subtitle: str
    date: dt_date | None = None
    amount: Decimal | None = None
    currency: str = "INR"


class IntelligenceQueryResponse(BaseModel):
    question: str
    intent: str
    answer: str
    method: str  # "sql_planner" or "llm_synthesized"
    latency_ms: int
    tokens_used: int
    data: dict[str, Any] = {}
    citations: list[IntelligenceCitation] = []


# ---- Notifications ----

class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    severity: str
    title: str
    message: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    is_read: bool
    created_at: datetime


# ---- Offline Sync ----

class SyncMutation(BaseModel):
    client_mutation_id: str = Field(max_length=128)
    entity_type: Literal["receipt", "product"]
    entity_id: uuid.UUID
    operation: Literal["upsert", "delete"]
    base_version: int | None = None
    payload: dict[str, Any] = {}


class SyncPushRequest(BaseModel):
    mutations: list[SyncMutation] = Field(max_length=100)


class SyncConflictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    base_version: int
    server_version: int
    client_payload: dict[str, Any]
    server_snapshot: dict[str, Any]
    resolution: str | None
    resolved_at: datetime | None
    created_at: datetime


class SyncResolveRequest(BaseModel):
    resolution: Literal["keep_server", "keep_client", "merged"]
    merged_payload: dict[str, Any] | None = None


# ---- Audit Log ----

class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action: str
    entity_type: str | None
    entity_id: str | None
    ip_address: str | None
    metadata_json: dict[str, Any]
    created_at: datetime


# ---- Email Import ----

class ImapImportRequest(BaseModel):
    host: str = Field(max_length=120)
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    folder: str = Field(default="INBOX", max_length=100)
    search_query: str = Field(default="invoice OR receipt OR order", max_length=200)
    max_messages: int = Field(default=10, ge=1, le=25)
