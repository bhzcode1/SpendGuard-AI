"""Comprehensive tests for SpendGuard AI Document Intelligence Engine."""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.ai.extractor import extract_tier0
from app.ai.gst import compute_gstin_check_char, extract_gstin_candidates, validate_gstin
from app.ai.llm_adapter import estimate_tokens, minimize_prompt_text
from app.ai.ocr import extract_text_from_document
from app.ai.pipeline import compute_duplicate_reason, run_document_pipeline
from app.ai.preprocessing import preprocess_receipt_image
from app.security import redact_pii
from app.storage import StorageError, detect_mime_from_bytes


def _make_valid_gstin(prefix14: str = "29ABCDE1234F1Z") -> str:
    return prefix14 + compute_gstin_check_char(prefix14)


def _render_receipt_pdf(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    c.setFont("Helvetica", 11)
    for line in lines:
        c.drawString(50, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


def _render_receipt_image(lines: list[str], rotate_deg: float = 0.0, size: tuple[int, int] = (1200, 900)) -> bytes:
    img = Image.new("RGB", size, color=(252, 252, 250))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 26)
    except OSError:
        font = ImageFont.load_default()
    y = 60
    for line in lines:
        draw.text((60, y), line, fill=(20, 20, 20), font=font)
        y += 46
    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor=(248, 248, 245))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_gstin_mod36_validation():
    valid = _make_valid_gstin("29ABCDE1234F1Z")
    assert validate_gstin(valid) is True
    # Flip check char -> must fail
    wrong_char = "0" if valid[-1] != "0" else "1"
    assert validate_gstin(valid[:-1] + wrong_char) is False
    # Invalid state code 99
    assert validate_gstin("99ABCDE1234F1Z" + compute_gstin_check_char("99ABCDE1234F1Z")) is False
    cands = extract_gstin_candidates(f"Supplier GSTIN: {valid}")
    assert cands and cands[0][0] == valid and cands[0][1] is True


def test_indian_gst_intracomp_extraction():
    gstin = _make_valid_gstin("27AAACI1681G1Z")
    text = f"""
    Croma - Infiniti Retail Ltd
    TAX INVOICE
    GSTIN: {gstin}
    Invoice No: CRM-2026-88412
    Invoice Date: 15/11/2026
    Sony WH-1000XM5 Headphones 8518 1 24990.00
    Serial No: SNXM5892341A
    Taxable Value: 21177.97
    CGST @ 9%: 1906.02
    SGST @ 9%: 1906.02
    Grand Total: Rs. 24,990.00
    Payment Mode: UPI
    1 Year Manufacturer Warranty
    14 days easy return policy
    """
    res = extract_tier0(text)
    assert res.merchant_name == "Croma"
    assert res.merchant_gstin == gstin
    assert res.gstin_valid is True
    assert res.invoice_number == "CRM-2026-88412"
    assert res.purchase_date == date(2026, 11, 15)
    assert res.currency == "INR"
    assert res.cgst_amount == Decimal("1906.02")
    assert res.sgst_amount == Decimal("1906.02")
    assert res.tax_total == Decimal("3812.04")
    assert res.total_amount == Decimal("24990.00")
    assert res.serial_number == "SNXM5892341A"
    assert res.warranty_months == 12
    assert res.warranty_expiry == date(2027, 11, 15)
    assert res.return_window_days == 14
    assert res.return_deadline == date(2026, 11, 29)
    assert res.category == "Electronics"
    assert res.overall_confidence >= 0.80


def test_zero_fabrication_for_incomplete_receipt():
    text = """
    Local Corner Bakery
    Date: 2026-12-01
    Sourdough Loaf 1 220.00
    Total: 220.00
    """
    res = extract_tier0(text)
    assert res.total_amount == Decimal("220.00")
    assert res.purchase_date == date(2026, 12, 1)
    # Must NEVER invent undocumented warranty, return deadline, GSTIN, or serial
    assert res.warranty_months is None
    assert res.warranty_expiry is None
    assert res.return_window_days is None
    assert res.return_deadline is None
    assert res.merchant_gstin is None
    assert res.serial_number is None


def test_repair_invoice_classification():
    text = """
    Apple Authorised Service Center
    Repair Invoice
    Invoice No: REP-4421
    Invoice Date: 10/12/2026
    Battery Replacement MacBook Air 1 12900.00
    IGST @ 18%: 2322.00
    Grand Total: INR 15222.00
    """
    res = extract_tier0(text)
    assert res.doc_type == "repair"
    assert res.category == "Repairs & Service"
    assert res.igst_amount == Decimal("2322.00")
    assert res.total_amount == Decimal("15222.00")


@pytest.mark.asyncio
async def test_digital_pdf_fast_path_skips_ocr():
    gstin = _make_valid_gstin("29AADCA4865K1Z")
    pdf = _render_receipt_pdf([
        "Amazon Seller Services Pvt Ltd",
        "TAX INVOICE",
        f"GSTIN: {gstin}",
        "Invoice No: AMZ-IN-774120",
        "Invoice Date: 05/10/2026",
        "Apple MacBook Air M3 Laptop 8471 1 99990.00",
        "Serial Number: C02ZQ987MD6R",
        "Subtotal: 84737.29",
        "CGST 9%: 7626.36",
        "SGST 9%: 7626.36",
        "Grand Total: INR 99990.00",
        "12 months manufacturer warranty",
        "10 days replacement",
    ])
    out = await run_document_pipeline(pdf, "application/pdf")
    assert out.processing_method == "pdf_text"
    assert out.extraction.merchant_name == "Amazon"
    assert out.extraction.invoice_number == "AMZ-IN-774120"
    assert out.extraction.total_amount == Decimal("99990.00")
    assert out.extraction.serial_number == "C02ZQ987MD6R"
    assert out.extraction.warranty_months == 12
    assert out.processing_ms < 500


@pytest.mark.asyncio
async def test_real_tesseract_ocr_on_skewed_image():
    img_bytes = _render_receipt_image(
        [
            "RELIANCE DIGITAL",
            "Invoice No: RD-2026-9901",
            "Invoice Date: 20/11/2026",
            "LG 27in 4K Monitor",
            "Subtotal: 25000.00",
            "IGST 18%: 4500.00",
            "Grand Total: 29500.00",
            "2 Year Warranty",
        ],
        rotate_deg=2.5,
    )
    out = await run_document_pipeline(img_bytes, "image/png", optimize=True)
    assert out.processing_method == "tesseract_optimized"
    assert "RELIANCE" in out.raw_text.upper()
    assert out.extraction.total_amount == Decimal("29500.00")
    assert out.extraction.warranty_months == 24


def test_email_eml_receipt_parsing():
    eml = (
        b"From: Amazon.in <auto-confirm@amazon.in>\r\n"
        b"Subject: Your Amazon.in order receipt\r\n"
        b"Date: Thu, 12 Nov 2026 10:15:00 +0530\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"Order Invoice No: 405-9823411\r\n"
        b"Order Date: 12/11/2026\r\n"
        b"Samsung Galaxy Buds3 Pro Earbuds 1 Rs. 19999.00\r\n"
        b"Grand Total: Rs. 19999.00\r\n"
        b"7 days return window\r\n"
    )
    res = extract_text_from_document(eml, "message/rfc822")
    assert res.method == "email_text"
    ext = extract_tier0(res.text)
    assert ext.merchant_name == "Amazon"
    assert ext.total_amount == Decimal("19999.00")
    assert ext.return_window_days == 7


def test_preprocessing_blur_warning():
    flat = Image.new("L", (400, 300), color=180)
    prep = preprocess_receipt_image(flat)
    assert any("blurry" in w.lower() for w in prep.warnings)


def test_duplicate_detection_signals():
    r1 = compute_duplicate_reason(
        file_sha256="abc", text_sha256="t1", merchant="Amazon", invoice_number="INV-1",
        purchase_date=date(2026, 1, 1), total_amount=Decimal("500.00"),
        candidate_sha256="abc", candidate_text_sha256="t2", candidate_merchant="X",
        candidate_invoice_number="Y", candidate_date=None, candidate_total=None,
    )
    assert r1 and "SHA-256" in r1
    r2 = compute_duplicate_reason(
        file_sha256="aaa", text_sha256="t1", merchant="Croma", invoice_number="CRM-10",
        purchase_date=date(2026, 5, 1), total_amount=Decimal("1000.00"),
        candidate_sha256="bbb", candidate_text_sha256="t2", candidate_merchant="Croma",
        candidate_invoice_number="CRM-10", candidate_date=date(2026, 5, 2), candidate_total=Decimal("1000.00"),
    )
    assert r2 and "CRM-10" in r2


def test_magic_byte_validation_and_pii_redaction():
    with pytest.raises(StorageError):
        detect_mime_from_bytes(b"MZ\x90\x00\x03\x00\x00\x00evil", "receipt.jpg")
    assert detect_mime_from_bytes(b"%PDF-1.7\n...", "fake.jpg") == "application/pdf"

    raw = "Email: alice@example.com Phone: +91 9876543210 Card: 4111 1111 1111 1234 PAN: ABCDE1234F\nGrand Total: 999.00"
    red = redact_pii(raw)
    assert "alice@example.com" not in red
    assert "9876543210" not in red
    assert "4111 1111 1111 1234" not in red
    assert "ABCDE1234F" not in red
    assert "Grand Total: 999.00" in red

    noisy = raw + "\nTerms and conditions apply forever\n" * 10
    compact = minimize_prompt_text(noisy)
    assert estimate_tokens(compact) < estimate_tokens(noisy)


def test_evidence_grounding_flags_hallucinated_llm_fields():
    from app.ai.pipeline import merge_llm_into_extraction
    from app.config import Settings

    raw_text = "Corner Cafe\nDate: 2026-11-10\nEspresso 1 180.00\nTotal: 180.00"
    tier0 = extract_tier0(raw_text)
    tier0.merchant_name = None
    tier0.serial_number = None
    tier0.warranty_months = None
    tier0.total_amount = None

    # Mix grounded value ("Corner Cafe", "180.00") with hallucinated values (serial + warranty)
    merged = merge_llm_into_extraction(
        tier0,
        {
            "merchant_name": "Corner Cafe",
            "total_amount": "180.00",
            "serial_number": "FAKE-SN-999999",
            "warranty_months": 24,
        },
        raw_text=raw_text,
    )
    assert merged.provenance["merchant_name"]["evidence_snippet"] is not None
    assert merged.provenance["merchant_name"]["confidence"] >= 0.80
    assert merged.provenance["total_amount"]["needs_review"] is False
    # Hallucinated fields MUST be capped at low confidence and trigger manual review
    assert merged.provenance["serial_number"]["needs_review"] is True
    assert merged.provenance["serial_number"]["confidence"] <= 0.50
    assert merged.provenance["warranty_months"]["needs_review"] is True
    assert merged.needs_review is True
    assert merged.overall_confidence <= 0.68
    assert any("serial number" in i["message"].lower() for i in merged.validation_issues)

    # Zero-key Ollama escalation gate check
    from app.ai.pipeline import _should_escalate_to_llm

    assert _should_escalate_to_llm(Settings(llm_provider="ollama", llm_api_key="")) is True
    assert _should_escalate_to_llm(Settings(llm_provider="openai_compatible", llm_api_key="")) is False
    assert _should_escalate_to_llm(Settings(llm_provider="none", llm_api_key="abc")) is False


def test_tier0_classifies_split_ac_as_appliances_and_repair_doc():
    ac_text = (
        "Croma Infiniti Retail Ltd\n"
        "TAX INVOICE\n"
        "LG 1.5 Ton 5 Star Dual Inverter Split AC 8415 1 47200.00\n"
        "Grand Total: INR 47200.00\n"
    )
    ac_res = extract_tier0(ac_text)
    assert ac_res.merchant_name == "Croma"
    assert ac_res.category == "Appliances"

    repair_text = (
        "Dell Authorized Service Center Bengaluru\n"
        "REPAIR INVOICE\n"
        "Display hinge replacement service 9987 1 14500.00\n"
        "Grand Total: INR 14500.00\n"
    )
    repair_res = extract_tier0(repair_text)
    assert repair_res.doc_type == "repair"
    assert repair_res.category == "Repairs & Service"

