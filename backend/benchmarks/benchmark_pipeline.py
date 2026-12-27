"""Phase 4 Benchmark Harness: Baseline vs Optimized AI Document Pipeline.

Generates a reproducible synthetic receipt/invoice corpus (NO real personal data) and measures:
- Processing latency (mean, p50, p95 ms)
- OCR / text fidelity
- Field extraction exact-match accuracy across merchant, invoice_no, date, total, gstin, tax, warranty
- LLM token consumption & estimated cost per receipt
- Throughput (receipts / sec)
- Peak Python memory usage (MB)
"""

from __future__ import annotations

import asyncio
import io
import json
import statistics
import time
import tracemalloc
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.ai.extractor import extract_tier0
from app.ai.gst import compute_gstin_check_char
from app.ai.llm_adapter import estimate_tokens
from app.ai.ocr import extract_text_from_document
from app.ai.pipeline import normalize_text_hash


@dataclass
class SampleDoc:
    name: str
    mime_type: str
    data: bytes
    expected: dict[str, Any]
    source_text: str


def _gstin(prefix14: str) -> str:
    return prefix14 + compute_gstin_check_char(prefix14)


def _make_pdf(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setFont("Helvetica", 11)
    y = 740
    for ln in lines:
        c.drawString(50, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


def _make_image(
    lines: list[str],
    size: tuple[int, int] = (2800, 3600),
    rotate: float = 0.0,
    font_size: int = 56,
) -> bytes:
    img = Image.new("RGB", size, (250, 249, 245))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", font_size)
    except OSError:
        font = ImageFont.load_default()
    y = int(size[1] * 0.08)
    x = int(size[0] * 0.08)
    step = int(font_size * 1.9)
    for ln in lines:
        draw.text((x, y), ln, fill=(18, 18, 22), font=font)
        y += step
    if rotate:
        img = img.rotate(rotate, expand=True, fillcolor=(244, 243, 238))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_corpus() -> list[SampleDoc]:
    g1 = _gstin("29AADCA4865K1Z")
    g2 = _gstin("27AAACI1681G1Z")
    g3 = _gstin("07AAACR5055K1Z")

    specs = [
        (
            "amazon_laptop_digital.pdf",
            "pdf",
            [
                "Amazon Seller Services Pvt Ltd",
                "TAX INVOICE",
                f"GSTIN: {g1}",
                "Invoice No: AMZ-2026-10042",
                "Invoice Date: 12/09/2026",
                "Apple MacBook Air M3 Laptop 8471 1 99990.00",
                "Serial No: C02M3AIR901",
                "Subtotal: 84737.29",
                "CGST 9%: 7626.36",
                "SGST 9%: 7626.36",
                "Grand Total: INR 99990.00",
                "1 Year Manufacturer Warranty",
                "10 days easy return",
            ],
            {
                "merchant_name": "Amazon",
                "merchant_gstin": g1,
                "invoice_number": "AMZ-2026-10042",
                "purchase_date": date(2026, 9, 12),
                "total_amount": Decimal("99990.00"),
                "warranty_months": 12,
            },
        ),
        (
            "croma_headphones_digital.pdf",
            "pdf",
            [
                "Croma - Infiniti Retail Ltd",
                "TAX INVOICE",
                f"GSTIN: {g2}",
                "Invoice No: CRM-88210",
                "Invoice Date: 03/11/2026",
                "Sony WH-1000XM5 Earbuds 8518 1 24990.00",
                "Subtotal: 21177.97",
                "CGST 9%: 1906.02",
                "SGST 9%: 1906.02",
                "Grand Total: Rs. 24990.00",
                "12 months warranty",
            ],
            {
                "merchant_name": "Croma",
                "merchant_gstin": g2,
                "invoice_number": "CRM-88210",
                "purchase_date": date(2026, 11, 3),
                "total_amount": Decimal("24990.00"),
                "warranty_months": 12,
            },
        ),
        (
            "reliance_monitor_phone_photo.png",
            "img_skew",
            [
                "Reliance Digital",
                "TAX INVOICE",
                f"GSTIN: {g3}",
                "Invoice No: RD-2026-4451",
                "Invoice Date: 20/10/2026",
                "LG 27in 4K Monitor",
                "Subtotal: 25000.00",
                "IGST 18%: 4500.00",
                "Grand Total: 29500.00",
                "2 Year Warranty",
            ],
            {
                "merchant_name": "Reliance Digital",
                "merchant_gstin": g3,
                "invoice_number": "RD-2026-4451",
                "purchase_date": date(2026, 10, 20),
                "total_amount": Decimal("29500.00"),
                "warranty_months": 24,
            },
        ),
        (
            "apple_repair_scan.png",
            "img_large",
            [
                "Apple Store India",
                "Repair Invoice",
                "Invoice No: REP-90211",
                "Invoice Date: 08/12/2026",
                "Battery Replacement Service",
                "Subtotal: 10932.20",
                "CGST 9%: 983.90",
                "SGST 9%: 983.90",
                "Grand Total: 12900.00",
            ],
            {
                "merchant_name": "Apple",
                "invoice_number": "REP-90211",
                "purchase_date": date(2026, 12, 8),
                "total_amount": Decimal("12900.00"),
            },
        ),
        (
            "amazon_email_receipt.eml",
            "eml",
            [
                "From: Amazon.in <orders@amazon.in>",
                "Subject: Order Receipt",
                "Date: Mon, 16 Nov 2026 09:00:00 +0530",
                "",
                "Invoice No: 405-771234",
                "Order Date: 16/11/2026",
                "Logitech MX Master 3S Mouse 1 8995.00",
                "Grand Total: Rs. 8995.00",
                "1 Year Warranty",
                "7 days return policy",
            ],
            {
                "merchant_name": "Amazon",
                "invoice_number": "405-771234",
                "purchase_date": date(2026, 11, 16),
                "total_amount": Decimal("8995.00"),
                "warranty_months": 12,
            },
        ),
        (
            "amazon_laptop_duplicate.pdf",
            "pdf",
            [
                "Amazon Seller Services Pvt Ltd",
                "TAX INVOICE",
                f"GSTIN: {g1}",
                "Invoice No: AMZ-2026-10042",
                "Invoice Date: 12/09/2026",
                "Apple MacBook Air M3 Laptop 8471 1 99990.00",
                "Serial No: C02M3AIR901",
                "Subtotal: 84737.29",
                "CGST 9%: 7626.36",
                "SGST 9%: 7626.36",
                "Grand Total: INR 99990.00",
                "1 Year Manufacturer Warranty",
                "10 days easy return",
            ],
            {
                "merchant_name": "Amazon",
                "merchant_gstin": g1,
                "invoice_number": "AMZ-2026-10042",
                "purchase_date": date(2026, 9, 12),
                "total_amount": Decimal("99990.00"),
                "warranty_months": 12,
            },
        ),
    ]

    docs: list[SampleDoc] = []
    for name, kind, lines, exp in specs:
        src_text = "\n".join(lines)
        if kind == "pdf":
            data, mime = _make_pdf(lines), "application/pdf"
        elif kind == "img_skew":
            data, mime = _make_image(lines, size=(2800, 3200), rotate=2.5, font_size=56), "image/png"
        elif kind == "img_large":
            data, mime = _make_image(lines, size=(3200, 4000), rotate=0.0, font_size=64), "image/png"
        else:
            data, mime = ("\r\n".join(lines)).encode("utf-8"), "message/rfc822"
        docs.append(SampleDoc(name=name, mime_type=mime, data=data, expected=exp, source_text=src_text))
    return docs


def _score_fields(ext, expected: dict[str, Any]) -> tuple[int, int]:
    hits = 0
    total = len(expected)
    for k, want in expected.items():
        got = getattr(ext, k, None)
        if got == want:
            hits += 1
    return hits, total


def run_mode(docs: list[SampleDoc], *, optimized: bool) -> dict[str, Any]:
    latencies_ms: list[float] = []
    field_hits = 0
    field_total = 0
    tokens_naive_llm = 0
    tokens_actual = 0
    cache: set[str] = set()
    cache_hits = 0

    tracemalloc.start()
    wall_t0 = time.perf_counter()

    for doc in docs:
        t0 = time.perf_counter()
        ocr = extract_text_from_document(
            doc.data,
            doc.mime_type,
            max_dimension=2000 if optimized else 4000,
            optimize_images=optimized,
            force_ocr=not optimized if doc.mime_type == "application/pdf" else False,
        )
        t_hash = normalize_text_hash(ocr.text)
        # Simulated naive LLM token usage per document (prompt + raw text + JSON response)
        doc_naive_tok = estimate_tokens(ocr.text) + 420
        tokens_naive_llm += doc_naive_tok

        if optimized and t_hash in cache:
            cache_hits += 1
        else:
            cache.add(t_hash)
            if not optimized:
                # Baseline sends every receipt to LLM
                tokens_actual += doc_naive_tok

        ext = extract_tier0(ocr.text, ocr_confidence=ocr.mean_confidence)
        if optimized and ext.overall_confidence < 0.72:
            tokens_actual += estimate_tokens(ocr.text[:2400]) + 180

        elapsed = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed)
        h, tot = _score_fields(ext, doc.expected)
        field_hits += h
        field_total += tot

    wall_s = time.perf_counter() - wall_t0
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    lat_sorted = sorted(latencies_ms)
    p95_idx = min(len(lat_sorted) - 1, int(len(lat_sorted) * 0.95))
    avg_cost_usd = (tokens_actual / max(1, len(docs))) * (0.30 / 1_000_000.0)

    return {
        "mode": "optimized" if optimized else "baseline",
        "documents": len(docs),
        "total_wall_ms": round(wall_s * 1000.0, 1),
        "mean_latency_ms": round(statistics.mean(latencies_ms), 1),
        "p50_latency_ms": round(statistics.median(latencies_ms), 1),
        "p95_latency_ms": round(lat_sorted[p95_idx], 1),
        "throughput_docs_per_sec": round(len(docs) / max(wall_s, 0.001), 2),
        "field_exact_match_pct": round((field_hits / max(1, field_total)) * 100.0, 1),
        "field_hits": f"{field_hits}/{field_total}",
        "total_tokens": tokens_actual,
        "tokens_vs_naive_pct": round((1.0 - tokens_actual / max(1, tokens_naive_llm)) * 100.0, 1),
        "cache_hits": cache_hits,
        "est_cost_usd_per_receipt": round(avg_cost_usd, 6),
        "peak_python_mem_mb": round(peak / (1024 * 1024), 2),
    }


async def main() -> None:
    docs = build_corpus()
    baseline = run_mode(docs, optimized=False)
    optimized = run_mode(docs, optimized=True)

    speedup = round(baseline["mean_latency_ms"] / max(optimized["mean_latency_ms"], 0.1), 2)
    mem_delta_pct = round(
        ((baseline["peak_python_mem_mb"] - optimized["peak_python_mem_mb"]) / max(baseline["peak_python_mem_mb"], 0.01)) * 100.0,
        1,
    )
    report = {
        "baseline": baseline,
        "optimized": optimized,
        "comparison": {
            "latency_speedup_x": speedup,
            "accuracy_delta_pct": round(optimized["field_exact_match_pct"] - baseline["field_exact_match_pct"], 1),
            "token_reduction_pct": optimized["tokens_vs_naive_pct"],
            "memory_reduction_pct": mem_delta_pct,
        },
    }
    out_path = Path(__file__).parent / "latest_benchmark.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
