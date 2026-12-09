from paddleocr import PaddleOCR
import logging
import sys
from pathlib import Path
import numpy as np
from typing import List
from .config import OCR_LANG
from .ui_strings import ui_text


def bundled_model_options(lang: str) -> dict:
    if not getattr(sys, "frozen", False):
        return {"lang": lang}
    root = Path(__file__).resolve().parents[2] / "data" / "ocr"
    if lang != "en":
        raise RuntimeError(ui_text("error_253", path=root))
    detection = root / "PP-OCRv5_server_det"
    recognition = root / "en_PP-OCRv5_mobile_rec"
    for model in (detection, recognition):
        for name in ("inference.json", "inference.pdiparams", "inference.yml"):
            if not (model / name).is_file():
                raise RuntimeError(ui_text("error_253", path=model / name))
    return {
        "text_detection_model_name": detection.name,
        "text_detection_model_dir": str(detection),
        "text_recognition_model_name": recognition.name,
        "text_recognition_model_dir": str(recognition),
        "device": "cpu",
    }


class OCRHandler:
    def __init__(self, lang: str = OCR_LANG):
        self.logger = logging.getLogger(__name__)
        try:
            self.ocr = PaddleOCR(
                **bundled_model_options(lang),
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
            self.logger.info("PaddleOCR initialized successfully.")
        except Exception as e:
            self.logger.error(f"Failed to initialize PaddleOCR: {e}")
            raise

    def has_unrevealed_skills(self, image: np.ndarray) -> bool:
        texts = self.extract_text(image)
        if not texts:
            raise RuntimeError(ui_text('error_158'))
        return any(
            "?????" in "".join(text.split()).replace("\uff1f", "?")
            for text in texts
        )

    def extract_text(
        self, image: np.ndarray, *, skill_lines: bool = False
    ) -> List[str]:
        if image is None or image.size == 0:
            self.logger.warning("Empty image provided to extract_text.")
            return []

        try:
            pages = self.ocr.predict(np.ascontiguousarray(image))
            if not pages:
                self.logger.warning("PaddleOCR returned no result for the crop.")
                return []

            page = pages[0]
            texts = page["rec_texts"]
            if not skill_lines:
                return [text.strip() for text in texts if text.strip()]

            boxes = page["rec_boxes"]
            if len(texts) != len(boxes):
                raise ValueError(ui_text('error_159'))
            rows: list[list[tuple[float, str]]] = [[], []]
            midpoint = image.shape[0] / 2
            for text, box in zip(texts, boxes):
                text = " ".join(text.split())
                if text:
                    x1, y1, _, y2 = box
                    row = 0 if (y1 + y2) / 2 < midpoint else 1
                    rows[row].append((float(x1), text))

            if not all(rows):
                self.logger.warning(
                    "Incomplete skill OCR: expected text on both rows; read %r.",
                    texts,
                )
                return []
            return [
                " ".join(text for _, text in sorted(row, key=lambda item: item[0]))
                for row in rows
            ]
        except Exception as e:
            self.logger.error(f"OCR execution failed: {e}")
            return []
