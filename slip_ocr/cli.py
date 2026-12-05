"""อ่านสลิปหนึ่งภาพจาก command line

ตัวอย่าง:
    python -m slip_ocr path/to/slip.jpg --engine tesseract
    python -m slip_ocr path/to/slip.jpg --engine gemini --allow-external
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from .common import check_external_allowed, load_env
from .engines import ENGINES, create_engine
from .image_io import ImageValidationError, load_image


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="slip_ocr", description="อ่านข้อมูลจากรูปสลิปโอนเงิน 1 ภาพ")
    ap.add_argument("image", help="ไฟล์ .jpg / .jpeg / .png")
    ap.add_argument("--engine", default="tesseract", choices=list(ENGINES))
    ap.add_argument("--allow-external", action="store_true", help="ยืนยันว่าอนุญาตให้ส่งภาพออกนอกเครื่อง")
    ap.add_argument("--with-meta", action="store_true", help="แสดง meta (รูปแบบวันที่, คำเตือน, ตัวเลือกที่พบ)")
    args = ap.parse_args(argv)

    load_env()
    try:
        image = load_image(args.image)
    except ImageValidationError as exc:
        print(f"ไฟล์ไม่ผ่านการตรวจ: {exc}", file=sys.stderr)
        return 2

    check_external_allowed([args.engine], args.allow_external)
    try:
        engine = create_engine(args.engine)
    except RuntimeError as exc:
        print(f"เตรียม engine ไม่ได้: {exc}", file=sys.stderr)
        return 3

    t0 = time.perf_counter()
    try:
        out = engine.run(image)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 4
    elapsed = time.perf_counter() - t0

    # ผลลัพธ์พิมพ์ออก stdout เท่านั้น ไม่บันทึกไฟล์ใด ๆ
    if args.with_meta:
        payload = {"result": out.result, "meta": {**out.meta, "seconds": round(elapsed, 2)}}
    else:
        payload = out.result
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    if out.result["date"]:
        print(f"รูปแบบวันที่: {out.meta.get('date_format')}", file=sys.stderr)
    for w in out.meta.get("warnings", []):
        print(f"คำเตือน: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
