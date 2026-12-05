"""Interface กลางของ OCR engine ทุกตัว"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..image_io import ValidatedImage


@dataclass
class EngineOutput:
    result: dict[str, Any]           # ตาม schema (ผ่าน schema.finalize แล้ว)
    meta: dict[str, Any] = field(default_factory=dict)  # ข้อมูลประกอบ: date_format, warnings, เวลา, token


class Engine(ABC):
    #: ชื่อที่ใช้เรียกจาก command line
    name: str = "base"
    #: True = ภาพถูกส่งออกจากเครื่องไปบริการภายนอก (ต้องใช้ --allow-external)
    sends_image_externally: bool = False
    #: True = engine สร้าง JSON เอง (ไม่ได้ใช้ rule parser) -> evaluate จะลอง rule parser กับ raw_text ด้วย
    model_structured: bool = False

    @abstractmethod
    def run(self, image: ValidatedImage) -> EngineOutput:
        """อ่านภาพหนึ่งภาพ คืนผลลัพธ์ตาม schema"""
