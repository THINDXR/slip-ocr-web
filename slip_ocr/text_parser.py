"""แปลงข้อความ OCR ดิบ -> JSON ด้วยกฎ (regex + คำสำคัญ)

ขั้นนี้แยกจากการอ่านภาพโดยตั้งใจ เพื่อให้ตอนวัดผลบอกได้ว่าผิดเพราะ
"อ่านภาพ" (ข้อความถูกไม่ปรากฏใน raw text) หรือ "แปลงเป็น JSON" (มีใน raw text แต่ดึงผิด)

กติกา: ถ้าหาไม่เจอหรือกำกวม -> null + uncertain_fields  ไม่เดา
"""

from __future__ import annotations

import re
from typing import Any

from .schema import compact, empty_result, finalize, normalize_text

# ---------------------------------------------------------------- ธนาคาร
BANK_KEYWORDS: dict[str, list[str]] = {
    "KBANK": ["กสิกร", "kbank", "kasikorn", "kplus", "k+"],
    "SCB": ["ไทยพาณิชย์", "scb"],
    "BBL": ["ธนาคารกรุงเทพ", "ธ.กรุงเทพ", "bangkokbank", "bualuang", "บัวหลวง"],
    "KTB": ["กรุงไทย", "krungthai", "ktb"],
    "BAY": ["กรุงศรี", "krungsri"],
    "TTB": ["ทหารไทยธนชาต", "ทีทีบี", "ttb"],
    "GSB": ["ออมสิน", "mymo", "gsb"],
    "BAAC": ["ธ.ก.ส.", "ธกส", "baac"],
    "UOB": ["ยูโอบี", "uob"],
    "CIMB": ["ซีไอเอ็มบี", "cimb"],
    "KKP": ["เกียรตินาคิน", "kkp"],
    "LHB": ["แลนด์แอนด์เฮ้าส์", "lhbank"],
    "GHB": ["อาคารสงเคราะห์", "ghb"],
    "TISCO": ["ทิสโก้", "tisco"],
}

# ---------------------------------------------------------------- ประเภทรายการ (ลำดับสำคัญ)
TXN_KEYWORDS: list[tuple[str, list[str]]] = [
    ("bill_payment", ["จ่ายบิล", "ชำระบิล", "ชำระเงิน", "billpayment"]),
    ("topup", ["เติมเงิน", "topup"]),
    ("qr_payment", ["สแกนจ่าย", "จ่ายด้วยqr", "qrpayment"]),
    ("withdrawal", ["ถอนเงิน", "withdraw"]),
    ("transfer", ["โอนเงิน", "transfer", "พร้อมเพย์", "promptpay"]),
]

# ---------------------------------------------------------------- วันที่
THAI_MONTHS_FULL = [
    "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
]
THAI_MONTHS_ABBR = [
    "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
    "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
]
EN_MONTHS = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
    "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug", "Sep", "Sept", "Oct", "Nov", "Dec",
]


def _spaced(word: str) -> str:
    """ยอมให้ OCR แทรกช่องว่างระหว่างตัวอักษร และทำจุดหาย"""
    parts = []
    for ch in word:
        parts.append(r"\.?" if ch == "." else re.escape(ch))
    return r"\s*".join(parts)


_MONTH_ALTS = sorted(THAI_MONTHS_FULL + THAI_MONTHS_ABBR, key=len, reverse=True)
MONTH_RE = "(?:" + "|".join(_spaced(m) for m in _MONTH_ALTS) + "|" + "|".join(
    sorted(EN_MONTHS, key=len, reverse=True)
) + r"\.?)"
DATE_TEXT_RE = re.compile(
    rf"(?<!\d)(?P<day>\d{{1,2}})\s*(?P<month>{MONTH_RE})\s*(?P<year>\d{{4}}|\d{{2}})(?!\d)",
    re.IGNORECASE,
)
DATE_NUM_RE = re.compile(r"(?<![\d.,])(?P<day>\d{1,2})[/\-.](?P<month>\d{1,2})[/\-.](?P<year>\d{4}|\d{2})(?![\d.,])")

# ---------------------------------------------------------------- เวลา
TIME_RE = re.compile(r"(?<![\d.,:])(?P<h>[01]?\d|2[0-3])\s*:\s*(?P<m>[0-5]\d)(?:\s*:\s*(?P<s>[0-5]\d))?(?![\d.,])")
TIME_DOT_RE = re.compile(r"(?<![\d.,])(?P<h>[01]?\d|2[0-3])\.(?P<m>[0-5]\d)\s*น")

# ---------------------------------------------------------------- จำนวนเงิน
AMOUNT_KEYWORDS = ["จำนวนเงิน", "จำนวน", "ยอดเงิน", "ยอดโอน", "ยอดชำระ", "amount", "total"]
FEE_KEYWORDS = ["ค่าธรรมเนียม", "fee"]
MONEY_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})(?![\d])")
MONEY_BAHT_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?(?=(?:บาท|thb|฿))", re.IGNORECASE)

# ---------------------------------------------------------------- เลขอ้างอิง
REF_KEYWORDS = [
    "เลขที่รายการ", "รหัสอ้างอิง", "หมายเลขอ้างอิง", "เลขอ้างอิง", "เลขที่อ้างอิง",
    "transactionid", "referenceno", "reference", "ref.no", "refno", "ref",
]
REF_VALUE_RE = re.compile(r"[A-Za-z0-9]{6,}")

# ---------------------------------------------------------------- ผู้โอน/ผู้รับ
SENDER_LABELS = ["บัญชีต้นทาง", "ผู้โอน", "จาก"]
RECEIVER_LABELS = ["บัญชีปลายทาง", "ผู้รับเงิน", "ผู้รับ", "ไปยัง", "ไปที่", "ถึง"]
SENDER_EN = ["from"]
RECEIVER_EN = ["to"]


def _lines(raw: str) -> list[str]:
    return [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines() if ln.strip()]


def describe_date_format(date_value: str | None) -> str | None:
    """อธิบายรูปแบบวันที่ที่พบ โดยไม่แปลง พ.ศ./ค.ศ."""
    if not date_value:
        return None
    m = DATE_TEXT_RE.search(date_value) or DATE_NUM_RE.search(date_value)
    if not m:
        return "รูปแบบไม่รู้จัก เก็บตามที่อ่านได้"
    month = m.group("month")
    year = m.group("year")
    if month.isdigit():
        month_desc = "เดือนเป็นตัวเลข"
    elif re.search(r"[ก-๙]", month):
        month_desc = "เดือนภาษาไทยแบบย่อ" if "." in month or len(compact(month)) <= 4 else "เดือนภาษาไทยแบบเต็ม"
    else:
        month_desc = "เดือนภาษาอังกฤษ"
    y = int(year)
    if len(year) == 4 and y >= 2400:
        year_desc = "ปี 4 หลัก เป็น พ.ศ. (ไม่ได้แปลงเป็น ค.ศ.)"
    elif len(year) == 4:
        year_desc = "ปี 4 หลัก เป็น ค.ศ."
    elif re.search(r"[ก-๙]", month):
        year_desc = "ปี 2 หลัก ไม่ระบุยุค (สลิปไทยมักใช้ พ.ศ. ย่อ เช่น 69 = 2569) ไม่ได้แปลง"
    else:
        year_desc = "ปี 2 หลัก ไม่ระบุยุค ไม่ได้แปลง"
    return f"วัน {month_desc} {year_desc}"


def _find_date(lines: list[str]) -> tuple[str | None, list[str]]:
    found: list[str] = []
    for ln in lines:
        for m in DATE_TEXT_RE.finditer(ln):
            month = re.sub(r"\s+", "", m.group("month"))
            found.append(f"{m.group('day')} {month} {m.group('year')}")
        for m in DATE_NUM_RE.finditer(ln):
            found.append(re.sub(r"\s+", "", m.group(0)))
    unique = list(dict.fromkeys(found))
    return (unique[0] if len(unique) == 1 else None), unique


def _find_time(lines: list[str]) -> tuple[str | None, list[str]]:
    found: list[str] = []
    for ln in lines:
        for m in TIME_RE.finditer(ln):
            t = f"{m.group('h')}:{m.group('m')}" + (f":{m.group('s')}" if m.group("s") else "")
            found.append(t)
        for m in TIME_DOT_RE.finditer(ln):
            found.append(f"{m.group('h')}:{m.group('m')}")
    unique = list(dict.fromkeys(found))
    return (unique[0] if len(unique) == 1 else None), unique


def _money_in(text: str) -> list[str]:
    c = re.sub(r"\s+", "", text)
    vals = [m.group(1) for m in MONEY_RE.finditer(c)]
    vals += [m.group(1) + (m.group(2) or "") for m in MONEY_BAHT_RE.finditer(c)]
    return list(dict.fromkeys(vals))


def _find_amount(lines: list[str]) -> tuple[str | None, str, list[str]]:
    """คืน (ค่า, วิธีที่ได้มา, ตัวเลือกทั้งหมด)"""
    comp = [compact(ln) for ln in lines]
    keyword_hits: list[str] = []
    for i, c in enumerate(comp):
        if any(k in c for k in FEE_KEYWORDS):
            continue
        kw = next((k for k in AMOUNT_KEYWORDS if k in c), None)
        if not kw:
            continue
        vals = _money_in(lines[i])
        j = i + 1
        while not vals and j < min(i + 3, len(lines)):
            if not any(k in comp[j] for k in FEE_KEYWORDS):
                vals = _money_in(lines[j])
            j += 1
        keyword_hits += vals
    keyword_hits = list(dict.fromkeys(keyword_hits))
    if len(keyword_hits) == 1:
        return keyword_hits[0], "keyword", keyword_hits
    if len(keyword_hits) > 1:
        return None, "ambiguous", keyword_hits

    # fallback: ตัวเลขที่ตามด้วย "บาท/THB" (ไม่นับบรรทัดค่าธรรมเนียม)
    baht: list[str] = []
    for ln, c in zip(lines, comp):
        if any(k in c for k in FEE_KEYWORDS):
            continue
        cc = re.sub(r"\s+", "", ln)
        baht += [m.group(1) + (m.group(2) or "") for m in MONEY_BAHT_RE.finditer(cc)]
    baht = list(dict.fromkeys(baht))
    if len(baht) == 1:
        return baht[0], "fallback_baht", baht
    return None, "not_found" if not baht else "ambiguous", baht


def _find_banks(raw: str) -> list[str]:
    c = compact(raw)
    hits = []
    for code, kws in BANK_KEYWORDS.items():
        pos = [c.find(compact(k)) for k in kws if compact(k) in c]
        if pos:
            hits.append((min(pos), code))
    return [code for _, code in sorted(hits)]


def _find_txn(raw: str) -> str | None:
    c = compact(raw)
    for code, kws in TXN_KEYWORDS:
        if any(compact(k) in c for k in kws):
            return code
    return None


def _find_reference(lines: list[str]) -> tuple[str | None, list[str]]:
    found: list[str] = []
    for i, ln in enumerate(lines):
        c = compact(ln)
        kw = next((k for k in REF_KEYWORDS if compact(k) in c), None)
        if not kw:
            continue
        rest = c.split(compact(kw), 1)[1]
        rest = re.sub(r"^[:：.#\-]+", "", rest)
        m = REF_VALUE_RE.search(rest)
        if not m and i + 1 < len(lines):
            m = REF_VALUE_RE.search(compact(lines[i + 1]))
        if m and re.search(r"\d", m.group(0)):
            found.append(m.group(0).upper() if m.group(0).isascii() else m.group(0))
    unique = list(dict.fromkeys(found))
    return (unique[0] if len(unique) == 1 else None), unique


def _label_value(lines: list[str], th_labels: list[str], en_labels: list[str]) -> str | None:
    patterns = [re.compile(rf"^\s*{_spaced(lbl)}\s*[:：]?\s*(?P<rest>.*)$") for lbl in th_labels]
    patterns += [re.compile(rf"^\s*{lbl}\b\s*[:：]?\s*(?P<rest>.*)$", re.IGNORECASE) for lbl in en_labels]
    for i, ln in enumerate(lines):
        for p in patterns:
            m = p.match(ln)
            if not m:
                continue
            rest = m.group("rest").strip()
            candidate = rest if _looks_like_name(rest) else (lines[i + 1] if i + 1 < len(lines) else "")
            if _looks_like_name(candidate):
                return candidate
    return None


def _looks_like_name(text: str) -> bool:
    if not text or len(compact(text)) < 2:
        return False
    if re.fullmatch(r"[\dxX\-\s*.]+", text):  # เลขบัญชี
        return False
    if _find_banks(text) and len(compact(text)) <= 20:  # บรรทัดชื่อธนาคาร
        return False
    return True


def parse(raw_text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """raw text -> (result ตาม schema, meta สำหรับดีบัก)"""
    # raw_text ที่คืนให้ผู้ใช้เก็บตามที่ OCR อ่านได้ แต่ตอนค้นหาใช้ฉบับ normalize
    lines = _lines(normalize_text(raw_text or ""))
    result = empty_result()
    meta: dict[str, Any] = {"parser": "rules", "notes": []}

    banks = _find_banks(raw_text or "")
    meta["bank_candidates"] = banks
    uncertain_extra: list[str] = []
    if banks:
        result["bank"] = banks[0]
        if len(banks) > 1:
            uncertain_extra.append("bank")
            meta["notes"].append(f"พบหลายธนาคาร {banks} เลือกตัวที่ปรากฏก่อน (อาจเป็นธนาคารผู้รับ)")

    result["transaction_type"] = _find_txn(raw_text or "")

    amount, how, cands = _find_amount(lines)
    meta["amount_candidates"], meta["amount_method"] = cands, how
    result["amount"] = amount
    if how == "fallback_baht":
        uncertain_extra.append("amount")
        meta["notes"].append("amount ได้จากตัวเลขที่ตามด้วย 'บาท' ไม่ได้เจอคำว่า 'จำนวน'")

    result["date"], meta["date_candidates"] = _find_date(lines)
    result["time"], meta["time_candidates"] = _find_time(lines)
    result["reference_id"], meta["reference_candidates"] = _find_reference(lines)
    result["sender"] = _label_value(lines, SENDER_LABELS, SENDER_EN)
    result["receiver"] = _label_value(lines, RECEIVER_LABELS, RECEIVER_EN)

    result["uncertain_fields"] = uncertain_extra
    final, warnings = finalize(result, raw_text or "")
    meta["date_format"] = describe_date_format(final["date"])
    meta["warnings"] = warnings
    return final, meta
