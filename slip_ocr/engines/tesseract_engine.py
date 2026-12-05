"""Engine: Tesseract OCR (ติดตั้งในเครื่อง, ภาษาไทย+อังกฤษ) + rule parser

ภาพไม่ออกจากเครื่อง ไม่มีค่าใช้จ่าย
"""

from __future__ import annotations

import os

from PIL import ImageOps

from .. import text_parser
from ..image_io import ValidatedImage
from .base import Engine, EngineOutput


class TesseractEngine(Engine):
    name = "tesseract"
    sends_image_externally = False
    model_structured = False

    def __init__(self) -> None:
        try:
            import pytesseract  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("ต้องติดตั้ง pytesseract: pip install pytesseract") from exc
        import pytesseract

        cmd = os.environ.get("TESSERACT_CMD")
        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        self._tess = pytesseract
        self.lang = os.environ.get("TESSERACT_LANG") or "tha+eng"
        self.psm = os.environ.get("TESSERACT_PSM") or "6"
        try:
            langs = set(pytesseract.get_languages(config=""))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "เรียกโปรแกรม tesseract ไม่ได้ ติดตั้ง Tesseract และตั้ง TESSERACT_CMD ถ้าไม่อยู่ใน PATH"
            ) from exc
        missing = [lang for lang in self.lang.split("+") if lang not in langs]
        if missing:
            raise RuntimeError(f"Tesseract ไม่มีชุดภาษา {missing} (ต้องติดตั้ง tha.traineddata)")

    def _preprocess(self, image: ValidatedImage):
        im = image.to_pil()
        im = ImageOps.exif_transpose(im).convert("L")
        # สลิปจากมือถือมักกว้าง ~1080px ถ้าเล็กกว่านั้นขยาย 2 เท่าช่วยให้อ่านอักษรไทยดีขึ้น
        if im.width < 1000:
            im = im.resize((im.width * 2, im.height * 2))
        return ImageOps.autocontrast(im)

    def run(self, image: ValidatedImage) -> EngineOutput:
        im = self._preprocess(image)
        raw = self._tess.image_to_string(im, lang=self.lang, config=f"--psm {self.psm}")
        result, meta = text_parser.parse(raw)
        meta.update({"engine": self.name, "lang": self.lang, "psm": self.psm})
        return EngineOutput(result=result, meta=meta)
