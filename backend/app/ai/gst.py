"""Indian GSTIN validation (mod-36 checksum), state codes, and HSN/SAC helpers."""

from __future__ import annotations

import re

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})\b")
_LOOSE_GSTIN_RE = re.compile(r"\b([0-9O]{2}[A-Z]{5}[0-9O]{4}[A-Z]{1}[1-9A-Z]{1}[Z2][0-9A-Z]{1})\b")

GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand",
    "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra", "28": "Andhra Pradesh (Old)",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def compute_gstin_check_char(first_14: str) -> str:
    """Compute the 15th GSTIN check character using the official mod-36 weighted algorithm."""
    if len(first_14) != 14:
        raise ValueError("Expected 14 characters")
    total = 0
    for idx, ch in enumerate(first_14.upper()):
        val = _GSTIN_CHARS.find(ch)
        if val < 0:
            raise ValueError(f"Invalid GSTIN character: {ch}")
        factor = 2 if idx % 2 == 1 else 1
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    check_val = (36 - (total % 36)) % 36
    return _GSTIN_CHARS[check_val]


def validate_gstin(gstin: str) -> bool:
    """Return True iff `gstin` matches format, valid state code, and mod-36 check digit."""
    if not gstin:
        return False
    code = gstin.strip().upper()
    if len(code) != 15 or not _GSTIN_RE.fullmatch(code):
        return False
    if code[:2] not in GST_STATE_CODES:
        return False
    try:
        return compute_gstin_check_char(code[:14]) == code[14]
    except ValueError:
        return False


def extract_gstin_candidates(text: str) -> list[tuple[str, bool, str]]:
    """Return list of `(gstin, is_valid_checksum, state_name)` favoring supplier GSTINs."""
    upper = text.upper()
    seen: set[str] = set()
    results: list[tuple[str, bool, str]] = []
    for match in _GSTIN_RE.finditer(upper):
        code = match.group(1)
        if code in seen:
            continue
        seen.add(code)
        results.append((code, validate_gstin(code), GST_STATE_CODES.get(code[:2], "")))
    if not results:
        for match in _LOOSE_GSTIN_RE.finditer(upper):
            raw = match.group(1)
            normalized = raw[:2].replace("O", "0") + raw[2:7] + raw[7:11].replace("O", "0") + raw[11:13] + "Z" + raw[14]
            if normalized in seen:
                continue
            seen.add(normalized)
            if _GSTIN_RE.fullmatch(normalized):
                results.append((normalized, validate_gstin(normalized), GST_STATE_CODES.get(normalized[:2], "")))
    # Sort valid checksum candidates first
    results.sort(key=lambda x: (not x[1],))
    return results
