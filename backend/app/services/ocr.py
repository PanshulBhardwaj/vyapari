"""OCR layer.

* Digital PDFs: the embedded text layer is read directly (exact, confidence 1.0).
* Scanned PDFs and images: PaddleOCR (optional dependency, see requirements-ocr.txt).
  Detected words are regrouped into reading-order lines so the extractor sees a layout
  close to the printed invoice.
"""
import io
import logging
from dataclasses import dataclass

from app.config import get_settings

log = logging.getLogger("vyaparai.ocr")


class OCRUnavailable(RuntimeError):
    pass


@dataclass
class OCRResult:
    text: str
    engine: str
    confidence: float
    pages: int


_paddle = None


def _get_paddle():
    global _paddle
    if _paddle is None:
        try:
            from paddleocr import PaddleOCR  # type: ignore
        except ImportError as e:
            raise OCRUnavailable("PaddleOCR is not installed. Install backend/requirements-ocr.txt to process scanned invoices and images.") from e
        try:
            _paddle = PaddleOCR(lang="en", use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)
        except TypeError:  # PaddleOCR 2.x signature
            _paddle = PaddleOCR(lang="en", use_angle_cls=True, show_log=False)
    return _paddle


def _lines_from_boxes(boxes: list[tuple[float, float, float, str, float]]) -> tuple[str, float]:
    """boxes: (y_center, x_left, height, text, score). Group into lines by y proximity."""
    if not boxes:
        return "", 0.0
    boxes.sort(key=lambda b: (b[0], b[1]))
    lines: list[list] = []
    for b in boxes:
        if lines and abs(lines[-1][0][0] - b[0]) < max(b[2], lines[-1][0][2]) * 0.6:
            lines[-1].append(b)
        else:
            lines.append([b])
    text = "\n".join("  ".join(w[3] for w in sorted(line, key=lambda w: w[1])) for line in lines)
    conf = sum(b[4] for b in boxes) / len(boxes)
    return text, conf


def _paddle_image(img) -> tuple[str, float]:
    import numpy as np

    ocr = _get_paddle()
    arr = np.array(img.convert("RGB"))
    boxes = []
    if hasattr(ocr, "predict"):
        for res in ocr.predict(arr):
            data = res.json.get("res", res) if hasattr(res, "json") else res
            for text, score, poly in zip(data["rec_texts"], data["rec_scores"], data["rec_polys"]):
                ys = [p[1] for p in poly]; xs = [p[0] for p in poly]
                boxes.append(((min(ys) + max(ys)) / 2, min(xs), max(ys) - min(ys), text, float(score)))
    else:
        for page in ocr.ocr(arr, cls=True) or []:
            for poly, (text, score) in page or []:
                ys = [p[1] for p in poly]; xs = [p[0] for p in poly]
                boxes.append(((min(ys) + max(ys)) / 2, min(xs), max(ys) - min(ys), text, float(score)))
    return _lines_from_boxes(boxes)


def run_ocr(data: bytes, mime: str) -> OCRResult:
    engine_pref = get_settings().ocr_engine
    from PIL import Image

    if mime == "application/pdf":
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = len(pdf.pages)
            text = "\n".join((p.extract_text(layout=False) or "") for p in pdf.pages[:10])
        if len(text.strip()) >= 40 and engine_pref != "paddle":
            return OCRResult(text=text, engine="pdf-text-layer", confidence=1.0, pages=pages)
        # Scanned PDF: rasterise then OCR
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        parts, confs = [], []
        for i in range(min(len(doc), 5)):
            img = doc[i].render(scale=2.0).to_pil()
            t, c = _paddle_image(img)
            parts.append(t); confs.append(c)
        return OCRResult(text="\n".join(parts), engine="paddleocr", confidence=sum(confs) / max(len(confs), 1), pages=pages)

    img = Image.open(io.BytesIO(data))
    if max(img.size) > 3000:
        img.thumbnail((3000, 3000))
    text, conf = _paddle_image(img)
    return OCRResult(text=text, engine="paddleocr", confidence=conf, pages=1)
