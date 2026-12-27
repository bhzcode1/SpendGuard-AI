"""Fast, memory-safe receipt image preprocessing & quality assessment using Pillow + NumPy."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFilter, ImageOps

# Defense against decompression-bomb images (~60MP cap)
Image.MAX_IMAGE_PIXELS = 60_000_000


@dataclass
class PreprocessedImage:
    image: Image.Image
    original_size: tuple[int, int]
    processed_size: tuple[int, int]
    skew_angle: float = 0.0
    blur_score: float = 0.0
    brightness: float = 0.0
    warnings: list[str] = field(default_factory=list)


def _estimate_blur_score(gray_arr: np.ndarray) -> float:
    """Compute Laplacian variance approximation on a downsampled frame for fast blur detection."""
    step = max(1, min(gray_arr.shape) // 400)
    sample = gray_arr[::step, ::step].astype(np.float32)
    if sample.shape[0] < 4 or sample.shape[1] < 4:
        return 100.0
    lap = (
        -4.0 * sample[1:-1, 1:-1]
        + sample[:-2, 1:-1]
        + sample[2:, 1:-1]
        + sample[1:-1, :-2]
        + sample[1:-1, 2:]
    )
    return float(np.var(lap))


def _estimate_skew_angle(gray_arr: np.ndarray, max_angle: float = 6.0) -> float:
    """Fast projection-profile skew detector searching [-max_angle, +max_angle] in 0.5° steps."""
    h, w = gray_arr.shape
    scale = max(1, max(h, w) // 500)
    small = gray_arr[::scale, ::scale]
    threshold = float(np.percentile(small, 35))
    binary = (small < threshold).astype(np.uint8)
    if binary.sum() < 50:
        return 0.0

    best_angle = 0.0
    best_score = -1.0
    pil_bin = Image.fromarray(binary * 255)
    for angle_tenth in range(-int(max_angle * 2), int(max_angle * 2) + 1):
        angle = angle_tenth * 0.5
        rotated = pil_bin.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0)
        arr = np.asarray(rotated, dtype=np.float32)
        proj = arr.sum(axis=1)
        # Sharp peaks in horizontal projection indicate aligned text lines
        score = float(np.var(proj))
        if score > best_score:
            best_score = score
            best_angle = angle
    return best_angle


def _otsu_threshold(gray_arr: np.ndarray) -> int:
    """Compute Otsu global threshold via histogram (fast O(256) numpy)."""
    hist, _ = np.histogram(gray_arr.ravel(), bins=256, range=(0, 256))
    total = gray_arr.size
    sum_total = float(np.dot(np.arange(256), hist))
    sum_bg = 0.0
    weight_bg = 0
    best_var = 0.0
    best_thresh = 128
    for t in range(256):
        weight_bg += int(hist[t])
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += t * int(hist[t])
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg
        var_between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if var_between > best_var:
            best_var = var_between
            best_thresh = t
    return best_thresh


def preprocess_receipt_image(
    image: Image.Image,
    max_dimension: int = 2200,
    deskew: bool = True,
    binarize: bool = False,
) -> PreprocessedImage:
    """Optimize a receipt photo/scan for Tesseract 5 OCR accuracy & speed.

    Steps:
    1. Apply EXIF orientation.
    2. Downscale oversized phone photos to `max_dimension` (prevents 4x slow OCR with zero accuracy loss).
    3. Convert to grayscale & assess brightness / blur quality.
    4. Optionally deskew tilted scans via horizontal projection variance.
    5. Apply gentle autocontrast + unsharp mask (Tesseract 5 LSTM prefers clean grayscale over harsh binary).
    """
    warnings: list[str] = []
    img = ImageOps.exif_transpose(image)
    original_size = img.size

    if img.mode != "L":
        img = img.convert("L")

    # Smart resize: preserve aspect ratio, upscale tiny receipts lightly for OCR readability
    w, h = img.size
    longest = max(w, h)
    if longest > max_dimension:
        ratio = max_dimension / float(longest)
        img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.Resampling.LANCZOS)
    elif longest < 900 and longest > 0:
        ratio = min(2.0, 1200.0 / float(longest))
        img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.Resampling.BICUBIC)

    arr = np.asarray(img, dtype=np.uint8)
    brightness = float(arr.mean())
    contrast_std = float(arr[::4, ::4].std())
    blur_score = _estimate_blur_score(arr)

    if brightness < 60:
        warnings.append("Image appears very dark; extraction accuracy may be reduced.")
    elif brightness > 252 and contrast_std < 18:
        warnings.append("Image appears washed out or overexposed.")
    if blur_score < 28:
        warnings.append("Image appears blurry; please verify extracted numbers carefully.")
    if min(original_size) < 350:
        warnings.append("Low-resolution image detected.")

    # Contrast normalization & slight denoising/sharpening
    img = ImageOps.autocontrast(img, cutoff=1)

    skew_angle = 0.0
    if deskew:
        skew_arr = arr
        skew_angle = _estimate_skew_angle(skew_arr, max_angle=6.0)
        if abs(skew_angle) >= 1.0:
            bg = int(np.percentile(skew_arr[::4, ::4], 90))
            img = img.rotate(skew_angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=bg)
    del arr

    img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))

    if binarize:
        b_arr = np.asarray(img, dtype=np.uint8)
        thresh = _otsu_threshold(b_arr)
        img = Image.fromarray(((b_arr > thresh) * 255).astype(np.uint8), mode="L")

    return PreprocessedImage(
        image=img,
        original_size=original_size,
        processed_size=img.size,
        skew_angle=skew_angle,
        blur_score=round(blur_score, 2),
        brightness=round(brightness, 1),
        warnings=warnings,
    )
