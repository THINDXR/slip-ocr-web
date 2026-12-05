"""JSON schema ของผลลัพธ์ และการตรวจ/ทำความสะอาดค่าที่ทุก engine ต้องผ่าน

ทุก engine ต้องคืนค่าผ่าน finalize() เพื่อให้กติกาเหมือนกัน:
- field ที่อ่านไม่ได้ = null และอยู่ใน uncertain_fields
- amount เป็นตัวเลข ไม่มีเครื่องหมายคั่นหลักพัน
- ไม่มี key นอก schema
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

FIELDS = [
    "bank",
    "transaction_type",
    "amount",
    "date",
    "time",
    "sender",
    "receiver",
    "reference_id",
]

# รหัสธนาคารที่ใช้ทั้งใน output และ ground truth (ต้องตรงกันเพื่อวัด exact match)
BANK_CODES = [
    "KBANK", "SCB", "BBL", "KTB", "BAY", "TTB", "GSB", "BAAC",
    "UOB", "CIMB", "KKP", "LHB", "GHB", "TISCO",
]

TRANSACTION_TYPES = ["transfer", "bill_payment", "qr_payment", "topup", "withdrawal"]

# field ที่เป็น "รหัส" ที่ระบบจัดให้ ไม่ใช่ข้อความที่ปรากฏบนสลิปตรง ๆ
CODE_FIELDS = {"bank", "transaction_type"}


def empty_result() -> dict[str, Any]:
    result: dict[str, Any] = {f: None for f in FIELDS}
    result["raw_text"] = ""
    result["uncertain_fields"] = []
    return result


def normalize_text(text: str) -> str:
    """ทำให้อักษรไทยที่หน้าตาเหมือนกันเป็นรหัสเดียวกัน

    OCR (โดยเฉพาะ Tesseract) มักคืน "ำ" เป็น นิคหิต+สระอา (U+0E4D U+0E32)
    ซึ่งดูเหมือนกันแต่ทำให้ค้นคำว่า "จำนวน" ไม่เจอ
    """
    text = unicodedata.normalize("NFC", str(text))
    return text.replace("ํา", "ำ")


def compact(text: str | None) -> str:
    """ตัดช่องว่างทั้งหมดและทำเป็นตัวพิมพ์เล็ก ใช้เทียบข้อความแบบทนต่อช่องว่างที่ OCR แทรก"""
    if not text:
        return ""
    return re.sub(r"\s+", "", normalize_text(text)).lower()


def parse_amount(value: Any) -> float | None:
    """แปลง '1,500.00 บาท' -> 1500.0  คืน None ถ้าแปลงไม่ได้อย่างชัดเจน"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    text = str(value)
    text = re.sub(r"(บาท|thb|฿|\s)", "", text, flags=re.IGNORECASE)
    text = text.replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", text):
        return None
    return round(float(text), 2)


def amount_text_variants(amount: float) -> list[str]:
    """รูปแบบข้อความที่จำนวนเงินอาจปรากฏใน raw text (ใช้ตรวจว่าอ่านภาพถูกไหม)"""
    variants = {f"{amount:,.2f}", f"{amount:.2f}"}
    if float(amount).is_integer():
        variants |= {f"{int(amount):,}", str(int(amount))}
    return sorted(variants, key=len, reverse=True)


def value_in_raw(field: str, value: Any, raw_text: str) -> bool:
    """ค่าที่ดึงได้ปรากฏใน raw text หรือไม่ (ไม่ใช้กับ field ที่เป็นรหัส)"""
    raw = compact(raw_text)
    if value is None or not raw:
        return False
    if field == "amount":
        return any(compact(v) in raw for v in amount_text_variants(float(value)))
    v = compact(value)
    if v in raw:
        return True
    # วันที่: OCR มักทำจุดหาย เช่น พ.ย. -> พย
    return v.replace(".", "") in raw.replace(".", "")


def finalize(result: dict[str, Any], raw_text: str | None = None) -> tuple[dict[str, Any], list[str]]:
    """บังคับให้ผลลัพธ์ตรง schema และคืนรายการคำเตือน"""
    warnings: list[str] = []
    out = empty_result()
    raw = raw_text if raw_text is not None else (result.get("raw_text") or "")
    out["raw_text"] = raw

    extra = set(result) - set(out)
    if extra:
        warnings.append(f"ตัด key ที่ไม่อยู่ใน schema ออก: {sorted(extra)}")

    uncertain = [f for f in (result.get("uncertain_fields") or []) if f in FIELDS]

    for f in FIELDS:
        v = result.get(f)
        if isinstance(v, str):
            v = re.sub(r"\s+", " ", normalize_text(v)).strip() or None
            if v is not None and v.lower() in {"null", "none", "n/a", "-"}:
                v = None
        if f == "amount" and v is not None:
            parsed = parse_amount(v)
            if parsed is None:
                warnings.append(f"amount '{v}' แปลงเป็นตัวเลขไม่ได้ -> null")
            v = parsed
        if f == "bank" and v is not None:
            v = str(v).upper()
            if v not in BANK_CODES:
                warnings.append(f"bank '{v}' ไม่อยู่ในรายการรหัสธนาคาร -> null")
                v = None
        if f == "transaction_type" and v is not None:
            v = str(v).lower()
            if v not in TRANSACTION_TYPES:
                warnings.append(f"transaction_type '{v}' ไม่อยู่ในรายการ -> null")
                v = None
        out[f] = v
        if v is None and f not in uncertain:
            uncertain.append(f)
        # ตรวจกติกา "ห้ามเดา": ค่าที่เป็นข้อความต้องพบใน raw text
        if v is not None and f not in CODE_FIELDS and raw and not value_in_raw(f, v, raw):
            warnings.append(f"ค่า {f}='{v}' ไม่พบใน raw_text (อาจเกิดจากการเดาหรือแปลงค่า) ตรวจด้วยตา")
            if f not in uncertain:
                uncertain.append(f)

    out["uncertain_fields"] = [f for f in FIELDS if f in uncertain]
    return out, warnings
