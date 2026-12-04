"""Process-level VisionExecutor limiting concurrent OCR/template matching (PRD 4.4 #9 / 6.2 / AC-F06-05)."""

from __future__ import annotations

import io
import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)


@dataclass
class OCRBox:
    text: str
    center: tuple[int, int]
    confidence: float


@dataclass
class VisionMatchResult:
    found: bool
    point: tuple[int, int] | None = None
    confidence: float = 0.0
    queue_ms: int = 0
    ambiguous: bool = False
    detail: str = ""


def normalize_ocr_text(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", "", nfkc).lower()


class VisionExecutor:
    """Thread-safe process-wide concurrency limiter for OCR and multi-scale template matching.

    Only consumes screenshot bytes — never touches device connections (PRD 5.2 #6).
    """

    def __init__(
        self,
        max_concurrency: int = 2,
        intra_op_threads: int = 2,
        ocr_backend: Callable[[bytes], list[OCRBox]] | None = None,
    ) -> None:
        self.max_concurrency = max(1, max_concurrency)
        self.intra_op_threads = max(1, intra_op_threads)
        self._sem = threading.Semaphore(self.max_concurrency)
        self._metrics_lock = threading.Lock()
        self._active = 0
        self.max_observed_concurrency = 0
        self._custom_ocr = ocr_backend
        self._rapid_ocr: Any = None
        self._rapid_ocr_init_attempted = False

    def _get_rapid_ocr(self) -> Any:
        if self._rapid_ocr_init_attempted:
            return self._rapid_ocr
        self._rapid_ocr_init_attempted = True
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._rapid_ocr = RapidOCR(
                intra_op_num_threads=self.intra_op_threads,
                inter_op_num_threads=1,
            )
            logger.info("RapidOCR preloaded (intra_op_threads=%d)", self.intra_op_threads)
        except Exception as exc:
            logger.info("RapidOCR optional runtime unavailable (%s); OCR fallback inactive", exc)
            self._rapid_ocr = None
        return self._rapid_ocr

    def _run_ocr_raw(self, image_bytes: bytes) -> list[OCRBox]:
        if self._custom_ocr is not None:
            return self._custom_ocr(image_bytes)
        engine = self._get_rapid_ocr()
        if engine is None:
            return []
        res, _ = engine(image_bytes)
        boxes: list[OCRBox] = []
        for item in res or []:
            poly, txt, score = item[0], str(item[1]), float(item[2])
            xs = [int(p[0]) for p in poly]
            ys = [int(p[1]) for p in poly]
            boxes.append(
                OCRBox(
                    text=txt,
                    center=((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2),
                    confidence=score,
                )
            )
        return boxes

    def find_ocr_text(
        self,
        image_bytes: bytes,
        target_text: str,
        hint_point: tuple[int, int] | None = None,
    ) -> VisionMatchResult:
        t_submit = time.perf_counter()
        self._sem.acquire()
        queue_ms = int((time.perf_counter() - t_submit) * 1000)
        with self._metrics_lock:
            self._active += 1
            if self._active > self.max_observed_concurrency:
                self.max_observed_concurrency = self._active
        try:
            boxes = self._run_ocr_raw(image_bytes)
            needle = normalize_ocr_text(target_text)
            exact = [b for b in boxes if normalize_ocr_text(b.text) == needle]
            candidates = exact or [
                b for b in boxes if needle and needle in normalize_ocr_text(b.text)
            ]
            if not candidates:
                return VisionMatchResult(found=False, queue_ms=queue_ms, detail="OCR 未命中")
            ambiguous = len(candidates) > 1 and hint_point is None
            if hint_point is not None:
                hx, hy = hint_point
                best = min(
                    candidates,
                    key=lambda b: (b.center[0] - hx) ** 2 + (b.center[1] - hy) ** 2,
                )
            else:
                best = max(candidates, key=lambda b: b.confidence)
            return VisionMatchResult(
                found=True,
                point=best.center,
                confidence=best.confidence,
                queue_ms=queue_ms,
                ambiguous=ambiguous,
                detail=f"OCR 命中「{best.text}」",
            )
        finally:
            with self._metrics_lock:
                self._active -= 1
            self._sem.release()

    def match_template(
        self,
        image_bytes: bytes,
        template_bytes: bytes,
        *,
        hint_point: tuple[int, int] | None = None,
        threshold: float = 0.80,
    ) -> VisionMatchResult:
        """PRD 6.2 Tier 3: Grayscale multi-scale (0.8-1.2, step 0.08) template match; 50% local ROI first."""
        t_submit = time.perf_counter()
        self._sem.acquire()
        queue_ms = int((time.perf_counter() - t_submit) * 1000)
        with self._metrics_lock:
            self._active += 1
            if self._active > self.max_observed_concurrency:
                self.max_observed_concurrency = self._active
        try:
            try:
                import cv2
                import numpy as np
            except ImportError:
                return VisionMatchResult(
                    found=False, queue_ms=queue_ms, detail="OpenCV 未安装，跳过模板匹配"
                )

            scr_arr = np.frombuffer(image_bytes, dtype=np.uint8)
            tpl_arr = np.frombuffer(template_bytes, dtype=np.uint8)
            scr = cv2.imdecode(scr_arr, cv2.IMREAD_GRAYSCALE)
            tpl = cv2.imdecode(tpl_arr, cv2.IMREAD_GRAYSCALE)
            if scr is None or tpl is None:
                return VisionMatchResult(found=False, queue_ms=queue_ms, detail="图像解码失败")

            sh, sw = scr.shape[:2]
            th, tw = tpl.shape[:2]
            scales = [round(0.80 + 0.08 * i, 2) for i in range(6)]  # 0.80..1.20 step 0.08

            def _search_region(
                rx1: int, ry1: int, rx2: int, ry2: int
            ) -> tuple[float, tuple[int, int] | None]:
                region = scr[ry1:ry2, rx1:rx2]
                rh, rw = region.shape[:2]
                best_val = -1.0
                best_pt: tuple[int, int] | None = None
                for sc in scales:
                    ntw, nth = int(tw * sc), int(th * sc)
                    if ntw < 8 or nth < 8 or ntw > rw or nth > rh:
                        continue
                    resized = cv2.resize(tpl, (ntw, nth))
                    res = cv2.matchTemplate(region, resized, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, max_loc = cv2.minMaxLoc(res)
                    if max_val > best_val:
                        best_val = float(max_val)
                        best_pt = (rx1 + max_loc[0] + ntw // 2, ry1 + max_loc[1] + nth // 2)
                return best_val, best_pt

            # Search 50% local ROI around hint_point first, then full screen
            if hint_point is not None:
                hx, hy = hint_point
                rx1 = max(0, hx - sw // 4)
                ry1 = max(0, hy - sh // 4)
                rx2 = min(sw, hx + sw // 4)
                ry2 = min(sh, hy + sh // 4)
                val, pt = _search_region(rx1, ry1, rx2, ry2)
                if val >= threshold and pt is not None:
                    return VisionMatchResult(
                        found=True,
                        point=pt,
                        confidence=val,
                        queue_ms=queue_ms,
                        detail="ROI模板命中",
                    )

            val, pt = _search_region(0, 0, sw, sh)
            if val >= threshold and pt is not None:
                return VisionMatchResult(
                    found=True, point=pt, confidence=val, queue_ms=queue_ms, detail="全屏模板命中"
                )
            return VisionMatchResult(
                found=False, confidence=max(0.0, val), queue_ms=queue_ms, detail="模板匹配低于阈值"
            )
        finally:
            with self._metrics_lock:
                self._active -= 1
            self._sem.release()


def image_bytes_to_webp(image_bytes: bytes, quality: int = 75) -> bytes:
    with Image.open(io.BytesIO(image_bytes)) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="WEBP", quality=quality)
        return buf.getvalue()
