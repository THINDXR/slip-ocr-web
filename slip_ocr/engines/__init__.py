"""Registry ของ OCR engine

เพิ่ม engine ใหม่: สร้างไฟล์ในโฟลเดอร์นี้ที่ subclass Engine แล้วเพิ่มชื่อใน ENGINES
(import แบบ lazy เพื่อให้ engine ที่ยังไม่ได้ติดตั้ง library ไม่ทำให้ตัวอื่นพัง)
"""

from __future__ import annotations

import importlib

from .base import Engine, EngineOutput

ENGINES: dict[str, str] = {
    "tesseract": "slip_ocr.engines.tesseract_engine:TesseractEngine",
    "gemini": "slip_ocr.engines.gemini_engine:GeminiEngine",
    # "azure": "slip_ocr.engines.azure_engine:AzureEngine",  # ตัวอย่างการเพิ่ม (ดู README)
}


def get_engine_class(name: str) -> type[Engine]:
    if name not in ENGINES:
        raise ValueError(f"ไม่รู้จัก engine '{name}' (มี: {', '.join(ENGINES)})")
    module_name, cls_name = ENGINES[name].split(":")
    return getattr(importlib.import_module(module_name), cls_name)


def create_engine(name: str) -> Engine:
    return get_engine_class(name)()


__all__ = ["Engine", "EngineOutput", "ENGINES", "create_engine", "get_engine_class"]
