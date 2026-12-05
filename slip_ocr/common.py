"""ส่วนที่ CLI และ evaluate ใช้ร่วมกัน"""

from __future__ import annotations

import sys

from .engines import get_engine_class

EXTERNAL_WARNING = (
    "⚠️  engine '{name}' จะส่งภาพสลิปออกจากเครื่องไปยังบริการภายนอก "
    "ใช้เฉพาะสลิปที่ปกปิดชื่อ เลขบัญชี และ reference ID แล้ว หรือข้อมูลตัวอย่างที่ได้รับอนุญาต"
)


def load_env() -> None:
    """โหลด .env ถ้าติดตั้ง python-dotenv ไว้ (ไม่บังคับ)"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def check_external_allowed(engine_names: list[str], allow_external: bool) -> None:
    for name in engine_names:
        cls = get_engine_class(name)
        if cls.sends_image_externally:
            print(EXTERNAL_WARNING.format(name=name), file=sys.stderr)
            if not allow_external:
                sys.exit(
                    f"หยุด: '{name}' ส่งภาพออกนอกเครื่อง ต้องใส่ --allow-external เพื่อยืนยัน"
                )
