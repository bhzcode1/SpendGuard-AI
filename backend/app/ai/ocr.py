"""Multi-format OCR and digital document text extraction (PDF fast-path, Tesseract 5, EML, TXT)."""

from __future__ import annotations

import email
import html
import io
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from email import policy
from pathlib import Path

import pytesseract
from PIL import Image
from pypdf import PdfReader

from app.ai.preprocessing import preprocess_receipt_image

_HTML_TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)
_MULTI_NL_RE = re.compile(r"\n{3,}")
_MULTI_SP_RE = re.compile(r"[ \t]{2,}")


@dataclass
class OCRResult:
    text: str
    method: str  # "pdf_text", "email_text", "plain_text", "tesseract_optimized", "tesseract_raw", "pdf_ocr"
    page_count: int = 1
    mean_confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)


def _tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _pdftoppm_available() -> bool:
    return shutil.which("pdftoppm") is not None


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<(br|/p|/div|/tr|/li)[^>]*>", "\n", raw_html, flags=re.IGNORECASE)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _MULTI_SP_RE.sub(" ", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def _ocr_pil_image(img: Image.Image, lang: str = "eng", psm: int = 6) -> tuple[str, float]:
    """Run Tesseract and return `(text, mean_word_confidence_0_to_1)`."""
    if not _tesseract_available():
        return "", 0.0
    config = f"--oem 3 --psm {psm}"
    data = pytesseract.image_to_data(
        img, lang=lang, config=config, output_type=pytesseract.Output.DICT
    )
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except (ValueError, TypeError):
            conf = -1.0
        if conf >= 0:
            confs.append(conf / 100.0)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    text = "\n".join(" ".join(words) for words in lines.values())
    mean_conf = sum(confs) / len(confs) if confs else 0.0
    return text.strip(), round(mean_conf, 3)


def _rasterize_pdf_pages(pdf_bytes: bytes, dpi: int = 200, max_pages: int = 20) -> list[Image.Image]:
    if not _pdftoppm_available():
        return []
    with tempfile.TemporaryDirectory(prefix="sg_pdf_") as tmpdir:
        pdf_path = Path(tmpdir) / "input.pdf"
        pdf_path.write_bytes(pdf_bytes)
        out_prefix = Path(tmpdir) / "page"
        cmd = [
            "pdftoppm", "-r", str(dpi), "-png",
            "-f", "1", "-l", str(max_pages),
            str(pdf_path), str(out_prefix),
        ]
        subprocess.run(cmd, check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        images: list[Image.Image] = []
        for img_path in sorted(Path(tmpdir).glob("page-*.png")):
            with Image.open(img_path) as im:
                images.append(im.copy())
        return images


def extract_text_from_document(
    data: bytes,
    mime_type: str,
    *,
    lang: str = "eng",
    max_dimension: int = 2200,
    max_pages: int = 20,
    optimize_images: bool = True,
    force_ocr: bool = False,
) -> OCRResult:
    """Extract text from PDF, image, EML email, or plain text document.

    When `optimize_images=True` and `force_ocr=False`, digital PDFs take a zero-OCR fast path
    (often 20x–40x faster with ~100% character accuracy) and images are preprocessed before OCR.
    """
    if mime_type == "text/plain":
        text = data.decode("utf-8", errors="replace").strip()
        return OCRResult(text=text, method="plain_text", page_count=1, mean_confidence=0.99)

    if mime_type == "message/rfc822":
        msg = email.message_from_bytes(data, policy=policy.default)
        parts: list[str] = []
        for hdr in ("From", "Subject", "Date"):
            val = msg.get(hdr)
            if val:
                parts.append(f"{hdr}: {val}")
        body_part = msg.get_body(preferencelist=("plain", "html"))
        if body_part is not None:
            content = body_part.get_content()
            if body_part.get_content_type() == "text/html":
                content = _strip_html(str(content))
            parts.append(str(content))
        # Check for PDF/text attachments inside email invoice
        warnings: list[str] = []
        for att in msg.iter_attachments():
            att_type = att.get_content_type()
            att_bytes = att.get_payload(decode=True) or b""
            if att_type == "application/pdf" and att_bytes:
                sub = extract_text_from_document(
                    att_bytes, "application/pdf", lang=lang, max_dimension=max_dimension, max_pages=max_pages
                )
                parts.append(sub.text)
                warnings.extend(sub.warnings)
        combined = "\n\n".join(p for p in parts if p).strip()
        return OCRResult(
            text=combined,
            method="email_text",
            page_count=1,
            mean_confidence=0.96 if combined else 0.0,
            warnings=warnings,
        )

    if mime_type == "application/pdf":
        warnings: list[str] = []
        try:
            reader = PdfReader(io.BytesIO(data))
            page_count = len(reader.pages)
        except Exception as exc:
            return OCRResult(
                text="",
                method="pdf_error",
                page_count=0,
                mean_confidence=0.0,
                warnings=[f"PDF appears corrupted or unreadable ({type(exc).__name__}); manual entry required."],
            )
        if page_count > max_pages:
            warnings.append(f"PDF has {page_count} pages; processed first {max_pages} pages.")
        pages_to_read = min(page_count, max_pages)

        if not force_ocr:
            extracted_pages = []
            for idx in range(pages_to_read):
                try:
                    extracted_pages.append(reader.pages[idx].extract_text() or "")
                except Exception:
                    extracted_pages.append("")
            embedded = "\n\n".join(p.strip() for p in extracted_pages if p.strip())
            if len(embedded) >= 40:
                return OCRResult(
                    text=embedded,
                    method="pdf_text",
                    page_count=page_count,
                    mean_confidence=0.98,
                    warnings=warnings,
                )

        # Fallback: rasterize scanned PDF and run Tesseract OCR
        dpi = 200 if optimize_images else 300
        try:
            images = _rasterize_pdf_pages(data, dpi=dpi, max_pages=max_pages)
        except Exception as exc:
            warnings.append(f"Scanned PDF rasterization failed ({type(exc).__name__}); manual review required.")
            return OCRResult(
                text="",
                method="pdf_ocr_error",
                page_count=page_count,
                mean_confidence=0.0,
                warnings=list(dict.fromkeys(warnings)),
            )
        texts: list[str] = []
        confs: list[float] = []
        for im in images:
            if optimize_images:
                prep = preprocess_receipt_image(im, max_dimension=max_dimension, deskew=True)
                warnings.extend(prep.warnings)
                target = prep.image
            else:
                target = im
            t, c = _ocr_pil_image(target, lang=lang, psm=6)
            if t:
                texts.append(t)
                confs.append(c)
        return OCRResult(
            text="\n\n".join(texts).strip(),
            method="pdf_ocr" if optimize_images else "tesseract_raw",
            page_count=page_count,
            mean_confidence=round(sum(confs) / len(confs), 3) if confs else 0.0,
            warnings=list(dict.fromkeys(warnings)),
        )

    # Image documents (JPG, PNG, WEBP, TIFF)
    try:
        raw_img_ctx = Image.open(io.BytesIO(data))
        raw_img_ctx.load()
    except Exception as exc:
        return OCRResult(
            text="",
            method="image_error",
            page_count=0,
            mean_confidence=0.0,
            warnings=[f"Image file appears corrupted or truncated ({type(exc).__name__}); manual entry required."],
        )
    with raw_img_ctx as raw_img:
        warnings = []
        if optimize_images:
            prep = preprocess_receipt_image(raw_img, max_dimension=max_dimension, deskew=True)
            warnings.extend(prep.warnings)
            target = prep.image
            method = "tesseract_optimized"
        else:
            target = raw_img.copy()
            method = "tesseract_raw"
        text, conf = _ocr_pil_image(target, lang=lang, psm=6)
        # If PSM 6 returns very sparse text, retry with sparse text PSM 11 (common for wide invoices)
        if optimize_images and len(text) < 40 and _tesseract_available():
            alt_text, alt_conf = _ocr_pil_image(target, lang=lang, psm=11)
            if len(alt_text) > len(text):
                text, conf = alt_text, alt_conf
        return OCRResult(
            text=text,
            method=method,
            page_count=1,
            mean_confidence=conf,
            warnings=warnings,
        )
