"""Engine: Gemini API (ส่งภาพให้โมเดล multimodal อ่านและคืน JSON)

คำเตือน: ภาพสลิปถูกส่งออกจากเครื่องไปยังเซิร์ฟเวอร์ของ Google
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

from .. import text_parser
from ..image_io import ValidatedImage
from ..schema import BANK_CODES, FIELDS, TRANSACTION_TYPES, finalize
from .base import Engine, EngineOutput

DEFAULT_MODEL = "gemini-3.7-flash"

PROMPT = f"""You are an OCR system for Thai bank transfer slips. Read ONLY what is visible in the image.

Step 1: put a faithful transcription of ALL visible text into "raw_text", line by line, top to bottom,
exactly as printed (Thai and English, keep digits, commas, dots, masked characters like xxx-x-x1234).
Do not correct, translate or reformat anything in raw_text.

Step 2: fill the fields from what you transcribed:
- bank: the bank/app that issued this slip, one of {BANK_CODES}; null if not identifiable from visible text or logo
- transaction_type: one of {TRANSACTION_TYPES}; null if not stated on the slip
- amount: the transferred amount as a JSON number without thousands separators (e.g. 1500.00 -> 1500.0). Not the fee.
- date: exactly as printed (e.g. "29 พ.ย. 69"). Do NOT convert Buddhist Era (พ.ศ.) to Gregorian.
- time: as printed, HH:MM or HH:MM:SS, without "น."
- sender, receiver: names exactly as printed (keep masking, titles like นาย/นาง/น.ส.)
- reference_id: transaction/reference number exactly as printed
- date_format_note: one short sentence describing the date format you saw (e.g. day + Thai abbreviated month + 2-digit BE year)
- uncertain_fields: names of fields you could not read with confidence

Rules: never guess or infer values that are not visible. If unreadable or absent -> null and add the
field name to uncertain_fields. Do not categorize the expense. Output a single JSON object with keys:
{FIELDS + ["raw_text", "uncertain_fields", "date_format_note"]}
"""


def _explain_error(exc: Exception, model: str) -> str:
    """แปลง error จาก Gemini เป็นคำแนะนำภาษาไทย (ไม่แสดง API key)"""
    msg = f"{type(exc).__name__}: {exc}"
    low = msg.lower()
    if "timeout" in low or "timed out" in low:
        hint = "หมดเวลารอ ตรวจอินเทอร์เน็ต/VPN หรือเพิ่ม GEMINI_TIMEOUT_SEC ใน .env"
    elif "api key not valid" in low or "api_key_invalid" in low or ("400" in low and "key" in low):
        hint = "API key ไม่ถูกต้อง คัดลอกใหม่จาก aistudio.google.com/apikey"
    elif "403" in low or "permission" in low:
        hint = "key ไม่มีสิทธิ์ใช้ API นี้ ตรวจโปรเจกต์ใน AI Studio"
    elif "404" in low or "not found" in low:
        hint = f"ไม่พบโมเดล '{model}' แก้ GEMINI_MODEL ใน .env เป็นรุ่นที่ AI Studio แสดง"
    elif "429" in low or "resource_exhausted" in low or "quota" in low:
        hint = "เกินโควตาแบบฟรี รอสักครู่แล้วลองใหม่"
    elif "ssl" in low or "certificate" in low or "connect" in low:
        hint = "เชื่อมต่อ Google ไม่ได้ ตรวจอินเทอร์เน็ต/VPN/firewall"
    else:
        hint = "ดูข้อความ error ด้านบน"
    return f"เรียก Gemini ไม่สำเร็จ: {hint}\nรายละเอียด: {msg[:500]}"


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return json.loads(text)


class GeminiEngine(Engine):
    name = "gemini"
    sends_image_externally = True
    model_structured = True

    def __init__(self, client=None) -> None:
        self.model = os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL
        if client is not None:  # ใช้ใน unit test
            self._client = client
            return
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("ไม่พบ GEMINI_API_KEY ใน environment (ดู .env.example)")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError("ต้องติดตั้ง google-genai: pip install google-genai") from exc
        # timeout กันโปรแกรมค้างเงียบเมื่อเครือข่ายมีปัญหา (หน่วยของ HttpOptions คือ มิลลิวินาที)
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=self.timeout_sec * 1000)
        )

    @property
    def timeout_sec(self) -> int:
        return int(os.environ.get("GEMINI_TIMEOUT_SEC") or 90)

    def run(self, image: ValidatedImage) -> EngineOutput:
        from google.genai import types

        print(
            f"กำลังส่งภาพ {image.name} ไปที่ Gemini ({self.model}) รอได้สูงสุด {self.timeout_sec} วินาที...",
            file=sys.stderr, flush=True,
        )
        t0 = time.perf_counter()
        try:
            resp = self._client.models.generate_content(
                model=self.model,
                contents=[types.Part.from_bytes(data=image.data, mime_type=image.mime), PROMPT],
                config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
            )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(_explain_error(exc, self.model)) from exc
        print(f"ได้คำตอบจาก Gemini ใน {time.perf_counter() - t0:.1f} วินาที", file=sys.stderr, flush=True)
        meta: dict = {"engine": self.name, "model": self.model, "warnings": []}
        usage = getattr(resp, "usage_metadata", None)
        if usage is not None:
            meta["input_tokens"] = getattr(usage, "prompt_token_count", None)
            meta["output_tokens"] = getattr(usage, "candidates_token_count", None)

        try:
            data = _extract_json(resp.text or "")
        except (json.JSONDecodeError, TypeError) as exc:
            meta["warnings"].append(f"โมเดลไม่ได้คืน JSON ที่ถูกต้อง: {exc}")
            meta["raw_model_output"] = (resp.text or "")[:2000]
            data = {"raw_text": ""}

        meta["model_date_format_note"] = data.get("date_format_note")
        result, warnings = finalize(data, data.get("raw_text") or "")
        meta["warnings"] += warnings
        meta["date_format"] = text_parser.describe_date_format(result["date"])
        return EngineOutput(result=result, meta=meta)
