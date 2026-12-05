"""สร้างสลิป "สังเคราะห์" ด้วยข้อมูลปลอม สำหรับทดสอบว่าโค้ดทำงานครบ (smoke test)

⚠️ ภาพเหล่านี้ไม่เหมือนสลิปจริง (ไม่มีโลโก้ พื้นหลัง ลายน้ำ หรือการบีบอัดจากแอป)
ห้ามใช้ผลจากภาพชุดนี้เป็นตัวเลขความแม่นยำของระบบ

    python tests/make_synthetic_slips.py --out synthetic_samples
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/tlwg/Loma.otf",
    "/usr/share/fonts/truetype/tlwg/Loma.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "/System/Library/Fonts/Supplemental/Thonburi.ttc",
]

SLIPS = [
    {
        "file": "synthetic_01.png",
        "lines": [
            "โอนเงินสำเร็จ",
            "29 พ.ย. 69 13:05 น.",
            "จาก",
            "นาย ทดสอบ ตัวอย่าง",
            "ธ.กสิกรไทย",
            "xxx-x-x1234-x",
            "ไปยัง",
            "น.ส. สมมุติ ข้อมูลปลอม",
            "ธ.กสิกรไทย",
            "xxx-x-x5678-x",
            "เลขที่รายการ: 016333130512ATF04321",
            "จำนวน: 1,500.00 บาท",
            "ค่าธรรมเนียม: 0.00 บาท",
        ],
        "gt": {"bank": "KBANK", "transaction_type": "transfer", "amount": "1500.00",
               "date": "29 พ.ย. 69", "time": "13:05", "sender": "นาย ทดสอบ ตัวอย่าง",
               "receiver": "น.ส. สมมุติ ข้อมูลปลอม", "reference_id": "016333130512ATF04321"},
    },
    {
        "file": "synthetic_02.png",
        "lines": [
            "SCB  ไทยพาณิชย์",
            "โอนเงินสำเร็จ",
            "1 ธ.ค. 2569 - 08:41",
            "รหัสอ้างอิง: 202612010841SCB77",
            "จาก นาย ปลอม ทดลอง",
            "xxx-xxx123-4",
            "ไปยัง ร้าน ตัวอย่าง จำกัด",
            "จำนวนเงิน",
            "12,345.50",
        ],
        "gt": {"bank": "SCB", "transaction_type": "transfer", "amount": "12345.50",
               "date": "1 ธ.ค. 2569", "time": "08:41", "sender": "นาย ปลอม ทดลอง",
               "receiver": "ร้าน ตัวอย่าง จำกัด", "reference_id": "202612010841SCB77"},
    },
    {
        "file": "synthetic_03.png",
        "lines": [
            "Krungthai",
            "Transfer Successful",
            "05 Dec 2026  19:20:15",
            "From  MR TEST SAMPLE",
            "To  MS DEMO PERSON",
            "Amount  250.00 THB",
            "Fee  0.00 THB",
            "Ref No. KTB2612051920ABC",
        ],
        "gt": {"bank": "KTB", "transaction_type": "transfer", "amount": "250.00",
               "date": "05 Dec 2026", "time": "19:20:15", "sender": "MR TEST SAMPLE",
               "receiver": "MS DEMO PERSON", "reference_id": "KTB2612051920ABC"},
    },
]

FIELDS = ["bank", "transaction_type", "amount", "date", "time", "sender", "receiver", "reference_id"]


def find_font(size: int):
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    raise SystemExit("ไม่พบฟอนต์ไทย แก้ FONT_CANDIDATES ในไฟล์นี้")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("synthetic_samples"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    font = find_font(40)
    small = find_font(24)
    for s in SLIPS:
        h = 120 + 70 * len(s["lines"])
        im = Image.new("RGB", (1080, h), "white")
        d = ImageDraw.Draw(im)
        d.text((40, 20), "SYNTHETIC / ข้อมูลปลอม ไม่ใช่สลิปจริง", fill=(200, 0, 0), font=small)
        y = 80
        for ln in s["lines"]:
            d.text((60, y), ln, fill="black", font=font)
            y += 70
        im.save(args.out / s["file"])

    with (args.out / "ground_truth.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", *FIELDS])
        for s in SLIPS:
            w.writerow([s["file"], *[s["gt"][k] for k in FIELDS]])
    print(f"สร้าง {len(SLIPS)} ภาพใน {args.out}/ พร้อม ground_truth.csv")


if __name__ == "__main__":
    main()
