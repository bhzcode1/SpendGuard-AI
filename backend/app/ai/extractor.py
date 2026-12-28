"""Tier 0 deterministic invoice/receipt parser + Tier 1 validator & categorizer.

Design guarantee: NEVER fabricate missing fields (warranty, return window, serial number, GSTIN).
Every populated field carries provenance: value, confidence, source, evidence_snippet, needs_review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from dateutil import parser as date_parser

from app.ai.gst import extract_gstin_candidates

# ---- Compiled Regex Patterns (module-level for zero per-call compile overhead) ----

_CURRENCY_MAP = [
    (re.compile(r"(?:₹|INR|Rs\.?)\s*\d", re.IGNORECASE), "INR"),
    (re.compile(r"(?:\$|USD)\s*\d", re.IGNORECASE), "USD"),
    (re.compile(r"(?:€|EUR)\s*\d", re.IGNORECASE), "EUR"),
    (re.compile(r"(?:£|GBP)\s*\d", re.IGNORECASE), "GBP"),
]

_KNOWN_MERCHANTS = [
    ("Amazon", re.compile(r"\bamazon(?:\.in|\.com|\s+india|\s+seller|\s+retail)?\b", re.I)),
    ("Flipkart", re.compile(r"\bflipkart\b", re.I)),
    ("Croma", re.compile(r"\bcroma\b|infiniti\s+retail", re.I)),
    ("Reliance Digital", re.compile(r"reliance\s+digital|reliance\s+retail", re.I)),
    ("Apple", re.compile(r"\bapple\s+(?:store|india|inc|retail)\b", re.I)),
    ("Vijay Sales", re.compile(r"vijay\s+sales", re.I)),
    ("Dell", re.compile(r"\bdell\s+(?:india|technologies|inc|international)\b", re.I)),
    ("HP", re.compile(r"\bhp\s+(?:india|world|inc)\b|hewlett[- ]packard", re.I)),
    ("Lenovo", re.compile(r"\blenovo\b", re.I)),
    ("Samsung", re.compile(r"\bsamsung\b", re.I)),
    ("Best Buy", re.compile(r"best\s+buy", re.I)),
    ("Target", re.compile(r"\btarget\b", re.I)),
    ("Walmart", re.compile(r"\bwalmart\b", re.I)),
    ("Swiggy", re.compile(r"\bswiggy\b", re.I)),
    ("Zomato", re.compile(r"\bzomato\b", re.I)),
    ("Uber", re.compile(r"\buber\b", re.I)),
    ("IKEA", re.compile(r"\bikea\b", re.I)),
    ("Decathlon", re.compile(r"\bdecathlon\b", re.I)),
    ("BigBasket", re.compile(r"big\s*basket", re.I)),
    ("Blinkit", re.compile(r"\bblinkit\b", re.I)),
    ("Myntra", re.compile(r"\bmyntra\b", re.I)),
    ("Tata Cliq", re.compile(r"tata\s*cliq", re.I)),
]

_INVOICE_NO_PATTERNS = [
    re.compile(r"(?:tax\s+)?invoice\s*(?:no\.?|number|#|id)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,32})", re.I),
    re.compile(r"(?:order|receipt|bill|inv)\s*(?:no\.?|number|#|id)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,32})", re.I),
    re.compile(r"\bINV[-/][A-Z0-9/\-]{3,28}\b", re.I),
]

_DATE_LABELED_RE = re.compile(
    r"(?:invoice\s*date|purchase\s*date|order\s*date|bill\s*date|date\s*of\s*invoice|dated|date)\s*[:\-]?\s*"
    r"(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|\d{4}[./\-]\d{1,2}[./\-]\d{1,2}|"
    r"\d{1,2}[\s\-](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[\s,\-]+\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
    re.I,
)
_DATE_GENERIC_RE = re.compile(
    r"\b(\d{1,2}[/\-]\d{1,2}[/\-]\d{4}|\d{4}[/\-]\d{1,2}[/\-]\d{1,2}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4})\b",
    re.I,
)

_AMT = r"(?:₹|Rs\.?|INR|USD|\$|EUR|€|GBP|£)?\s*([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)"

_GRAND_TOTAL_RES = [
    re.compile(r"(?:grand\s+total|total\s+payable|amount\s+payable|net\s+payable|invoice\s+total|total\s+amount|balance\s+due)\s*[:\-]?\s*" + _AMT, re.I),
    re.compile(r"^\s*total\s*(?:\(incl\.?[^)]*\))?\s*[:\-]?\s*" + _AMT + r"\s*$", re.I | re.M),
]
_SUBTOTAL_RE = re.compile(r"(?:sub\s*[- ]?total|taxable\s+(?:value|amount)|net\s+amount|total\s+before\s+tax)(?:\s*\([^)]{1,30}\))?\s*[:\-]?\s*" + _AMT, re.I)
_DISCOUNT_RE = re.compile(r"(?:discount|promo\s*code|savings|coupon)\s*[:\-]?\s*-?\s*" + _AMT, re.I)
_CGST_RE = re.compile(r"\bCGST(?:\s*@?\s*\d+(?:\.\d+)?%?)?\s*[:\-]?\s*" + _AMT, re.I)
_SGST_RE = re.compile(r"\b(?:SGST|UTGST)(?:\s*@?\s*\d+(?:\.\d+)?%?)?\s*[:\-]?\s*" + _AMT, re.I)
_IGST_RE = re.compile(r"\bIGST(?:\s*@?\s*\d+(?:\.\d+)?%?)?\s*[:\-]?\s*" + _AMT, re.I)
_CESS_RE = re.compile(r"\b(?:CESS|GST\s+CESS)(?:\s*@?\s*\d+(?:\.\d+)?%?)?\s*[:\-]?\s*" + _AMT, re.I)
_TAX_GENERIC_RE = re.compile(r"(?:total\s+gst|total\s+tax|sales\s+tax|vat)\s*(?:@?\s*\d+(?:\.\d+)?%?)?\s*[:\-]?\s*" + _AMT, re.I)

_PAYMENT_RE = re.compile(
    r"\b(UPI|Credit\s+Card|Debit\s+Card|Visa|Mastercard|Amex|RuPay|Net\s*Banking|EMI|Cash|PayPal|Apple\s+Pay|Google\s+Pay|GPay|PhonePe|Paytm|Amazon\s+Pay)\b",
    re.I,
)

_SERIAL_RE = re.compile(
    r"(?:serial\s*(?:no\.?|number|#)|s/n|sr\.?\s*no\.?|imei(?:\s*1)?|service\s*tag)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-]{5,24})",
    re.I,
)

_WARRANTY_MONTHS_RE = re.compile(
    r"(\d{1,2})\s*(?:-\s*)?(year|yr|month|mo)s?\s+(?:manufacturer\s+|limited\s+|brand\s+|official\s+|comprehensive\s+|on-?site\s+)?warranty",
    re.I,
)
_WARRANTY_ALT_RE = re.compile(
    r"warranty\s*(?:period|duration|term|coverage)?\s*[:\-]?\s*(\d{1,2})\s*(year|yr|month|mo)s?",
    re.I,
)
_WARRANTY_EXPIRY_RE = re.compile(
    r"warranty\s*(?:valid\s*(?:till|until|upto|up\s+to)|expir(?:y|es|ation)(?:\s*date)?)\s*[:\-]?\s*"
    r"(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|\d{4}[./\-]\d{1,2}[./\-]\d{1,2}|\d{1,2}\s+[A-Za-z]+\s+\d{4})",
    re.I,
)

_RETURN_WINDOW_RE = re.compile(
    r"(\d{1,3})\s*(?:-\s*)?day(?:s)?\s+(?:easy\s+|free\s+|hassle[- ]free\s+)?(?:return|replacement|exchange)",
    re.I,
)
_RETURN_ALT_RE = re.compile(
    r"(?:return|replacement)\s*(?:window|policy|period)?\s*[:\-]?\s*(?:within\s+)?(\d{1,3})\s*day(?:s)?",
    re.I,
)
_RETURN_BY_RE = re.compile(
    r"return(?:able)?\s*(?:by|before|till|until|window\s+closes?\s+on)\s*[:\-]?\s*"
    r"(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|\d{4}[./\-]\d{1,2}[./\-]\d{1,2}|\d{1,2}\s+[A-Za-z]+\s+\d{4})",
    re.I,
)

_DOC_TYPE_REPAIR_RE = re.compile(
    r"\b(repair\s+invoice|service\s+invoice|service\s+center|authorised\s+service|job\s+sheet|"
    r"screen\s+replacement|battery\s+replacement|labour\s+charges|labor\s+charges|spare\s+parts|maintenance)\b",
    re.I,
)
_DOC_TYPE_REFUND_RE = re.compile(r"\b(credit\s+note|refund\s+receipt|return\s+receipt|refunded)\b", re.I)

_LINE_ITEM_RE = re.compile(
    r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-(),./+]{3,90}?)"
    r"(?:\s+(?P<hsn>\d{4,8}))?"
    r"\s+(?P<qty>\d{1,3}(?:\.\d+)?)\s+"
    r"(?:₹|Rs\.?|INR|\$|USD|€|£)?\s*(?P<total>\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+\.\d{2})\s*$"
)
_SKIP_ITEM_WORDS = (
    "subtotal", "sub-total", "grand total", "total", "cgst", "sgst", "igst",
    "cess", "discount", "taxable", "shipping", "delivery", "invoice", "amount due",
    "balance", "qty", "description", "gstin", "hsn", "round off", "net payable",
)

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Electronics", ("laptop", "macbook", "notebook", "monitor", "smartphone", "iphone", "galaxy",
                     "pixel", "earbuds", "airpods", "headphone", "tablet", "ipad", "ssd", "keyboard",
                     "mouse", "charger", "router", "camera", "tv", "television", "speaker", "smartwatch",
                     "watch", "processor", "gpu", "ram", "graphics", "printer", "cable", "adapter")),
    ("Appliances", ("refrigerator", "fridge", "washing machine", "air conditioner", "split ac",
                    "window ac", "inverter ac", "dual inverter", "air cooler", "microwave",
                    "oven", "dishwasher", "purifier", "geyser", "vacuum", "mixer", "blender", "toaster")),
    ("Repairs & Service", ("repair", "service center", "screen replacement", "battery replacement",
                           "labour", "labor", "spare part", "maintenance", "servicing", "job sheet")),
    ("Furniture & Home", ("sofa", "chair", "desk", "table", "mattress", "bed", "lamp", "curtain",
                          "ikea", "shelf", "cabinet", "kitchenware", "cookware")),
    ("Groceries & Dining", ("milk", "bread", "rice", "vegetable", "fruit", "coffee", "restaurant",
                            "swiggy", "zomato", "bigbasket", "blinkit", "grocery", "supermarket", "cafe")),
    ("Apparel & Footwear", ("shirt", "jeans", "t-shirt", "dress", "jacket", "shoes", "sneakers",
                            "kurta", "myntra", "hoodie", "apparel", "cotton")),
    ("Travel & Transport", ("uber", "ola", "flight", "airline", "hotel", "indigo", "train",
                            "irctc", "fuel", "petrol", "diesel", "toll", "booking")),
    ("Health & Pharmacy", ("pharmacy", "medicine", "tablet", "capsule", "clinic", "hospital",
                           "diagnostic", "apollo", "1mg", "prescription", "health")),
    ("Software & Subscriptions", ("subscription", "cloud", "hosting", "license", "saas",
                                  "domain", "membership", "prime", "icloud", "adobe", "microsoft 365")),
]


@dataclass
class ExtractedField:
    value: Any
    confidence: float
    source: str  # "ocr_rule", "local_nlp", "llm", "user_verified"
    evidence_snippet: str | None = None
    needs_review: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value.isoformat() if hasattr(self.value, "isoformat") else (
                str(self.value) if isinstance(self.value, Decimal) else self.value
            ),
            "confidence": round(self.confidence, 3),
            "source": self.source,
            "evidence_snippet": self.evidence_snippet,
            "needs_review": self.needs_review,
        }


@dataclass
class ExtractionResult:
    doc_type: str = "purchase"
    merchant_name: str | None = None
    merchant_gstin: str | None = None
    gstin_valid: bool | None = None
    invoice_number: str | None = None
    purchase_date: date | None = None
    currency: str = "INR"
    subtotal: Decimal | None = None
    discount_amount: Decimal | None = None
    cgst_amount: Decimal | None = None
    sgst_amount: Decimal | None = None
    igst_amount: Decimal | None = None
    cess_amount: Decimal | None = None
    tax_total: Decimal | None = None
    total_amount: Decimal | None = None
    category: str = "Other"
    payment_method: str | None = None
    serial_number: str | None = None
    warranty_months: int | None = None
    warranty_expiry: date | None = None
    warranty_terms: str | None = None
    return_window_days: int | None = None
    return_deadline: date | None = None
    return_terms: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    validation_issues: list[dict[str, Any]] = field(default_factory=list)
    overall_confidence: float = 0.0
    needs_review: bool = False


def _to_decimal(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace(" ", "").strip()
    try:
        val = Decimal(cleaned)
        if val < 0 or val > Decimal("999999999.99"):
            return None
        return val.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    cleaned = raw.strip().rstrip(",.")
    try:
        # Prefer dayfirst for Indian DD/MM/YYYY invoices unless ISO YYYY-MM-DD
        dayfirst = not bool(re.match(r"^\d{4}[./\-]", cleaned))
        dt = date_parser.parse(cleaned, dayfirst=dayfirst, fuzzy=True)
        d = dt.date()
        if 2000 <= d.year <= date.today().year + 1:
            return d
        return None
    except (ValueError, OverflowError, TypeError):
        return None


def _parse_expiry_date(raw: str | None) -> date | None:
    """Parse future-friendly dates (for warranty expiry / return deadline)."""
    if not raw:
        return None
    cleaned = raw.strip().rstrip(",.")
    try:
        dayfirst = not bool(re.match(r"^\d{4}[./\-]", cleaned))
        dt = date_parser.parse(cleaned, dayfirst=dayfirst, fuzzy=True)
        d = dt.date()
        if 2000 <= d.year <= date.today().year + 15:
            return d
        return None
    except (ValueError, OverflowError, TypeError):
        return None


def _add_months(start: date, months: int) -> date:
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    # Handle month-end safely
    for day in (start.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, 1)


def _snippet(text: str, match: re.Match[str], pad: int = 30) -> str:
    start = max(0, match.start() - pad)
    end = min(len(text), match.end() + pad)
    return " ".join(text[start:end].split())[:140]


def _detect_currency(text: str, default_currency: str) -> str:
    for pattern, code in _CURRENCY_MAP:
        if pattern.search(text):
            return code
    if re.search(r"\b(?:GSTIN|CGST|SGST|IGST|HSN)\b", text, re.I):
        return "INR"
    return default_currency


def _classify_category(text: str, merchant: str | None, doc_type: str) -> tuple[str, float]:
    if doc_type in ("repair", "service"):
        return "Repairs & Service", 0.90
    haystack = f"{merchant or ''} {text}".lower()
    scores: dict[str, int] = {}
    for cat, words in _CATEGORY_KEYWORDS:
        hits = sum(1 for w in words if w in haystack)
        if hits:
            scores[cat] = hits
    if not scores:
        return "Other", 0.35
    best_cat, best_hits = max(scores.items(), key=lambda x: x[1])
    conf = min(0.95, 0.58 + 0.12 * best_hits)
    return best_cat, conf


def _extract_merchant(text: str, lines: list[str]) -> tuple[str | None, float, str | None]:
    for canonical, regex in _KNOWN_MERCHANTS:
        m = regex.search(text)
        if m:
            return canonical, 0.94, _snippet(text, m)

    # Heuristic: first meaningful non-boilerplate header line
    skip_prefix = re.compile(
        r"^(?:tax\s+invoice|invoice|receipt|original|duplicate|bill\s+of\s+supply|"
        r"cash\s+memo|gstin|date|order|sold\s+by|billing|shipping|from\s*:|subject\s*:|page\s+\d)",
        re.I,
    )
    for line in lines[:8]:
        cleaned = re.sub(r"\s+", " ", line).strip(" :-|*")
        if (
            3 <= len(cleaned) <= 60
            and not skip_prefix.search(cleaned)
            and re.search(r"[A-Za-z]{3,}", cleaned)
            and not re.fullmatch(r"[\d\W]+", cleaned)
        ):
            return cleaned, 0.62, cleaned
    # Email "From:" fallback
    m_from = re.search(r"^From:\s*\"?([A-Za-z0-9 .&\-']{2,60})\"?\s*<", text, re.M)
    if m_from:
        return m_from.group(1).strip(), 0.70, m_from.group(0)[:100]
    return None, 0.0, None


def _extract_line_items(lines: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw_line in lines:
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) < 8 or len(line) > 140:
            continue
        low = line.lower()
        if any(w in low for w in _SKIP_ITEM_WORDS):
            continue
        m = _LINE_ITEM_RE.match(line)
        if not m:
            continue
        desc = m.group("desc").strip(" -:|")
        if len(desc) < 3 or not re.search(r"[A-Za-z]{2,}", desc):
            continue
        qty = _to_decimal(m.group("qty")) or Decimal("1")
        total = _to_decimal(m.group("total"))
        if total is None or total == 0:
            continue
        unit_price = (total / qty).quantize(Decimal("0.01")) if qty > 0 else None
        items.append(
            {
                "description": desc[:280],
                "hsn_sac": m.group("hsn"),
                "quantity": float(qty),
                "unit_price": str(unit_price) if unit_price is not None else None,
                "line_total": str(total),
            }
        )
        if len(items) >= 40:
            break
    return items


def extract_tier0(
    text: str,
    ocr_confidence: float = 0.95,
    default_currency: str = "INR",
) -> ExtractionResult:
    """Deterministic Tier 0 extraction + Tier 1 mathematical & logical validation (0 LLM tokens)."""
    res = ExtractionResult(currency=_detect_currency(text, default_currency))
    if not text or not text.strip():
        res.needs_review = True
        res.validation_issues.append(
            {"field": "document", "severity": "error", "message": "No readable text found in document."}
        )
        return res

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    prov: dict[str, dict[str, Any]] = {}

    def record(name: str, val: Any, conf: float, snippet: str | None = None, source: str = "ocr_rule") -> None:
        scaled = max(0.0, min(0.99, conf * (0.55 + 0.45 * max(0.0, min(1.0, ocr_confidence)))))
        ef = ExtractedField(
            value=val,
            confidence=scaled,
            source=source,
            evidence_snippet=snippet,
            needs_review=scaled < 0.72,
        )
        prov[name] = ef.to_dict()

    # Document type
    if _DOC_TYPE_REFUND_RE.search(text):
        res.doc_type = "refund"
    elif _DOC_TYPE_REPAIR_RE.search(text):
        res.doc_type = "repair"
    else:
        res.doc_type = "purchase"

    # Merchant
    merchant, m_conf, m_snip = _extract_merchant(text, lines)
    if merchant:
        res.merchant_name = merchant
        record("merchant_name", merchant, m_conf, m_snip)

    # GSTIN + real mod-36 checksum verification
    gstin_cands = extract_gstin_candidates(text)
    if gstin_cands:
        gstin, is_valid, state = gstin_cands[0]
        res.merchant_gstin = gstin
        res.gstin_valid = is_valid
        record("merchant_gstin", gstin, 0.97 if is_valid else 0.58, f"{gstin} ({state})")
        if not is_valid:
            res.validation_issues.append(
                {
                    "field": "merchant_gstin",
                    "severity": "warning",
                    "message": f"Extracted GSTIN '{gstin}' failed mod-36 checksum validation; verify digits.",
                }
            )

    # Invoice number
    for pat in _INVOICE_NO_PATTERNS:
        m = pat.search(text)
        if m:
            inv = (m.group(1) if m.groups() else m.group(0)).strip(" .,:;")
            if inv.upper() not in ("DATE", "NUMBER", "TOTAL", "INVOICE", "GSTIN") and len(inv) >= 3:
                res.invoice_number = inv
                record("invoice_number", inv, 0.89, _snippet(text, m))
                break

    # Purchase date
    m_date = _DATE_LABELED_RE.search(text)
    if m_date:
        parsed = _parse_date(m_date.group(1))
        if parsed:
            res.purchase_date = parsed
            record("purchase_date", parsed, 0.92, _snippet(text, m_date))
    if res.purchase_date is None:
        m_gen = _DATE_GENERIC_RE.search(text)
        if m_gen:
            parsed = _parse_date(m_gen.group(1))
            if parsed:
                res.purchase_date = parsed
                record("purchase_date", parsed, 0.72, _snippet(text, m_gen))

    # Monetary amounts
    m_sub = _SUBTOTAL_RE.search(text)
    if m_sub:
        res.subtotal = _to_decimal(m_sub.group(1))
        if res.subtotal is not None:
            record("subtotal", res.subtotal, 0.88, _snippet(text, m_sub))

    m_disc = _DISCOUNT_RE.search(text)
    if m_disc:
        res.discount_amount = _to_decimal(m_disc.group(1))
        if res.discount_amount is not None:
            record("discount_amount", res.discount_amount, 0.84, _snippet(text, m_disc))

    m_cgst = _CGST_RE.search(text)
    if m_cgst:
        res.cgst_amount = _to_decimal(m_cgst.group(1))
        if res.cgst_amount is not None:
            record("cgst_amount", res.cgst_amount, 0.91, _snippet(text, m_cgst))

    m_sgst = _SGST_RE.search(text)
    if m_sgst:
        res.sgst_amount = _to_decimal(m_sgst.group(1))
        if res.sgst_amount is not None:
            record("sgst_amount", res.sgst_amount, 0.91, _snippet(text, m_sgst))

    m_igst = _IGST_RE.search(text)
    if m_igst:
        res.igst_amount = _to_decimal(m_igst.group(1))
        if res.igst_amount is not None:
            record("igst_amount", res.igst_amount, 0.91, _snippet(text, m_igst))

    m_cess = _CESS_RE.search(text)
    if m_cess:
        res.cess_amount = _to_decimal(m_cess.group(1))
        if res.cess_amount is not None:
            record("cess_amount", res.cess_amount, 0.88, _snippet(text, m_cess))

    gst_parts = [v for v in (res.cgst_amount, res.sgst_amount, res.igst_amount, res.cess_amount) if v is not None]
    if gst_parts:
        res.tax_total = sum(gst_parts, Decimal("0.00"))
        record("tax_total", res.tax_total, 0.92, "Sum of GST components", source="local_nlp")
    else:
        m_tax = _TAX_GENERIC_RE.search(text)
        if m_tax:
            res.tax_total = _to_decimal(m_tax.group(1))
            if res.tax_total is not None:
                record("tax_total", res.tax_total, 0.85, _snippet(text, m_tax))

    # Grand Total (prefer explicit Grand Total / Amount Payable)
    for pat in _GRAND_TOTAL_RES:
        matches = list(pat.finditer(text))
        if matches:
            last_match = matches[-1]
            val = _to_decimal(last_match.group(1))
            if val is not None and val > 0:
                res.total_amount = val
                record("total_amount", val, 0.94, _snippet(text, last_match))
                break

    # Fallback: largest labeled currency amount near bottom if still missing
    if res.total_amount is None:
        tail = "\n".join(lines[-8:])
        candidates = [_to_decimal(m.group(1)) for m in re.finditer(r"(?:₹|Rs\.?|INR|\$|USD|€|£)\s*([0-9,]+\.\d{2})", tail)]
        valid = [c for c in candidates if c is not None and c > 0]
        if valid:
            res.total_amount = max(valid)
            record("total_amount", res.total_amount, 0.65, "Largest currency amount near receipt footer")

    # Payment method
    m_pay = _PAYMENT_RE.search(text)
    if m_pay:
        res.payment_method = re.sub(r"\s+", " ", m_pay.group(1)).title()
        record("payment_method", res.payment_method, 0.86, _snippet(text, m_pay))

    # Serial number / IMEI / Service Tag (ONLY when explicitly printed)
    m_ser = _SERIAL_RE.search(text)
    if m_ser:
        serial = m_ser.group(1).strip()
        if len(serial) >= 6 and serial.upper() not in ("NUMBER", "INVOICE"):
            res.serial_number = serial
            record("serial_number", serial, 0.88, _snippet(text, m_ser))

    # Warranty (ONLY when explicitly documented — NEVER fabricate!)
    m_w_exp = _WARRANTY_EXPIRY_RE.search(text)
    if m_w_exp:
        w_date = _parse_expiry_date(m_w_exp.group(1))
        if w_date:
            res.warranty_expiry = w_date
            res.warranty_terms = _snippet(text, m_w_exp, pad=40)
            record("warranty_expiry", w_date, 0.90, res.warranty_terms)

    m_w = _WARRANTY_MONTHS_RE.search(text) or _WARRANTY_ALT_RE.search(text)
    if m_w:
        num = int(m_w.group(1))
        unit = m_w.group(2).lower()
        months = num * 12 if unit.startswith("y") else num
        if 1 <= months <= 120:
            res.warranty_months = months
            res.warranty_terms = res.warranty_terms or _snippet(text, m_w, pad=40)
            record("warranty_months", months, 0.91, res.warranty_terms)
            if res.warranty_expiry is None and res.purchase_date is not None:
                res.warranty_expiry = _add_months(res.purchase_date, months)
                record(
                    "warranty_expiry",
                    res.warranty_expiry,
                    0.87,
                    f"Computed from {res.purchase_date} + {months} months documented warranty",
                    source="local_nlp",
                )

    # Return policy (ONLY when explicitly documented — NEVER fabricate!)
    m_ret_by = _RETURN_BY_RE.search(text)
    if m_ret_by:
        r_date = _parse_expiry_date(m_ret_by.group(1))
        if r_date:
            res.return_deadline = r_date
            res.return_terms = _snippet(text, m_ret_by, pad=40)
            record("return_deadline", r_date, 0.90, res.return_terms)

    m_ret = _RETURN_WINDOW_RE.search(text) or _RETURN_ALT_RE.search(text)
    if m_ret:
        days = int(m_ret.group(1))
        if 1 <= days <= 180:
            res.return_window_days = days
            res.return_terms = res.return_terms or _snippet(text, m_ret, pad=40)
            record("return_window_days", days, 0.90, res.return_terms)
            if res.return_deadline is None and res.purchase_date is not None:
                res.return_deadline = res.purchase_date + timedelta(days=days)
                record(
                    "return_deadline",
                    res.return_deadline,
                    0.86,
                    f"Computed from {res.purchase_date} + {days} days documented return window",
                    source="local_nlp",
                )

    # Line items
    res.items = _extract_line_items(lines)

    # Category classification
    cat, cat_conf = _classify_category(text, res.merchant_name, res.doc_type)
    res.category = cat
    record("category", cat, cat_conf, source="local_nlp")

    # ---- Tier 1 Cross-Field Mathematical & Sanity Validation ----
    if (
        res.cgst_amount is not None
        and res.sgst_amount is not None
        and abs(res.cgst_amount - res.sgst_amount) > Decimal("1.00")
    ):
        res.validation_issues.append(
            {
                "field": "cgst_amount",
                "severity": "warning",
                "message": f"CGST ({res.cgst_amount}) and SGST ({res.sgst_amount}) normally match on intra-state invoices.",
            }
        )
    if res.igst_amount is not None and (res.cgst_amount or res.sgst_amount):
        res.validation_issues.append(
            {
                "field": "igst_amount",
                "severity": "warning",
                "message": "Both IGST and CGST/SGST were detected; verify intra-state vs inter-state tax.",
            }
        )
    if res.subtotal is not None and res.total_amount is not None:
        expected = res.subtotal + (res.tax_total or Decimal("0.00")) - (res.discount_amount or Decimal("0.00"))
        # Allow small rounding tolerance (INR round-off up to ₹2)
        if abs(expected - res.total_amount) > Decimal("2.00"):
            # Could be tax-inclusive subtotal; check if subtotal - discount ≈ total
            incl_expected = res.subtotal - (res.discount_amount or Decimal("0.00"))
            if abs(incl_expected - res.total_amount) > Decimal("2.00"):
                res.validation_issues.append(
                    {
                        "field": "total_amount",
                        "severity": "warning",
                        "message": f"Subtotal + tax - discount ({expected}) differs from total ({res.total_amount}).",
                    }
                )

    for required_field in ("merchant_name", "purchase_date", "total_amount"):
        if getattr(res, required_field) is None:
            res.validation_issues.append(
                {
                    "field": required_field,
                    "severity": "info",
                    "message": f"{required_field.replace('_', ' ').title()} could not be confidently extracted.",
                }
            )

    # Weighted overall confidence score
    weights = {
        "merchant_name": 0.22,
        "invoice_number": 0.14,
        "purchase_date": 0.22,
        "total_amount": 0.28,
        "tax_total": 0.08,
        "category": 0.06,
    }
    weighted_sum = 0.0
    for k, w in weights.items():
        if k in prov:
            weighted_sum += prov[k]["confidence"] * w
    # Slight penalty for unresolved warning issues
    warn_count = sum(1 for i in res.validation_issues if i["severity"] in ("warning", "error"))
    res.overall_confidence = round(max(0.0, min(0.99, weighted_sum - warn_count * 0.05)), 3)
    res.needs_review = (
        res.overall_confidence < 0.72
        or res.total_amount is None
        or res.purchase_date is None
        or warn_count > 0
    )
    res.provenance = prov
    return res
