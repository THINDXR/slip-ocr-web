"""ตรวจไฟล์ภาพก่อนประมวลผล: นามสกุล, magic bytes, ขนาดไฟล์, ขนาดภาพ

ภาพถูกอ่านเข้าหน่วยความจำเท่านั้น ไม่มีการคัดลอกหรือบันทึกไฟล์ภาพไปที่อื่น
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

ALLOWED_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
MAGIC = {
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
}
DEFAULT_MAX_MB = 10
MAX_PIXELS = 40_000_000  # กันภาพใหญ่ผิดปกติ / decompression bomb
MIN_SIDE = 200


class ImageValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ValidatedImage:
    path: Path
    data: bytes
    mime: str
    width: int
    height: int

    @property
    def name(self) -> str:
        return self.path.name

    def to_pil(self) -> Image.Image:
        return Image.open(io.BytesIO(self.data))


def max_bytes() -> int:
    mb = float(os.environ.get("SLIP_OCR_MAX_FILE_MB") or DEFAULT_MAX_MB)
    return int(mb * 1024 * 1024)


def load_image(path: str | Path) -> ValidatedImage:
    p = Path(path)
    if not p.is_file():
        raise ImageValidationError(f"ไม่พบไฟล์: {p}")
    size = p.stat().st_size
    if size > max_bytes():
        raise ImageValidationError(
            f"ไฟล์ใหญ่เกิน {max_bytes() / 1024 / 1024:.0f} MB ({size / 1024 / 1024:.1f} MB)"
        )
    return validate_bytes(p.read_bytes(), p.name)


def validate_bytes(data: bytes, filename: str) -> ValidatedImage:
    """ตรวจภาพที่อยู่ในหน่วยความจำ (ใช้กับไฟล์ที่อัปโหลดผ่านเว็บ) ไม่มีการเขียนลงดิสก์"""
    p = Path(Path(filename or "upload").name)  # ตัด path ที่ผู้ใช้ส่งมาทิ้ง เหลือแค่ชื่อไฟล์
    ext = p.suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ImageValidationError(f"รองรับเฉพาะ JPG, JPEG, PNG (ได้รับ '{ext or 'ไม่มีนามสกุล'}')")

    size = len(data)
    if size == 0:
        raise ImageValidationError("ไฟล์ว่าง")
    if size > max_bytes():
        raise ImageValidationError(
            f"ไฟล์ใหญ่เกิน {max_bytes() / 1024 / 1024:.0f} MB ({size / 1024 / 1024:.1f} MB)"
        )

    detected = next((m for m, sigs in MAGIC.items() if any(data.startswith(s) for s in sigs)), None)
    if detected is None:
        raise ImageValidationError("เนื้อไฟล์ไม่ใช่ JPEG หรือ PNG (ตรวจจาก magic bytes)")
    if detected != ALLOWED_EXT[ext]:
        raise ImageValidationError(f"นามสกุล {ext} ไม่ตรงกับชนิดไฟล์จริง ({detected})")

    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            width, height = im.size
    except Exception as exc:  # noqa: BLE001
        raise ImageValidationError(f"เปิดภาพไม่ได้หรือไฟล์เสีย: {exc}") from exc

    if width * height > MAX_PIXELS:
        raise ImageValidationError(f"ภาพใหญ่เกินไป ({width}x{height})")
    if min(width, height) < MIN_SIDE:
        raise ImageValidationError(f"ภาพเล็กเกินไปสำหรับ OCR ({width}x{height})")

    return ValidatedImage(path=p, data=data, mime=detected, width=width, height=height)
