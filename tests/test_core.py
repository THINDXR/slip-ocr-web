"""Unit test ที่ไม่ต้องใช้ API key หรือ Tesseract:  python -m pytest -q"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slip_ocr import text_parser  # noqa: E402
from slip_ocr.image_io import ImageValidationError, load_image  # noqa: E402
from slip_ocr.schema import finalize, parse_amount  # noqa: E402

KPLUS_TEXT = """โอนเงินสำเร็จ
29 พ.ย. 69 13:05 น.
จาก
นาย ทดสอบ ตัวอย่าง
ธ.กสิกรไทย
xxx-x-x1234-x
ไปยัง
น.ส. สมมุติ ข้อมูลปลอม
เลขที่รายการ: 016333130512ATF04321
จำนวน: 1,500.00 บาท
ค่าธรรมเนียม: 0.00 บาท
"""


def test_parse_amount():
    assert parse_amount("1,500.00 บาท") == 1500.0
    assert parse_amount("฿ 12,345.50") == 12345.5
    assert parse_amount(250) == 250.0
    assert parse_amount("หนึ่งพัน") is None


def test_rule_parser_kplus_like():
    r, meta = text_parser.parse(KPLUS_TEXT)
    assert r["amount"] == 1500.0
    assert r["date"] == "29 พ.ย. 69"
    assert r["time"] == "13:05"
    assert r["bank"] == "KBANK"
    assert r["transaction_type"] == "transfer"
    assert r["sender"] == "นาย ทดสอบ ตัวอย่าง"
    assert r["receiver"] == "น.ส. สมมุติ ข้อมูลปลอม"
    assert r["reference_id"] == "016333130512ATF04321"
    assert "พ.ศ." in meta["date_format"]


def test_ocr_noise_spaces_in_thai_month():
    r, _ = text_parser.parse("วันที่ 29 พ . ย . 69  13 : 05\nจำนวนเงิน 1, 500.00")
    assert r["date"] == "29 พ.ย. 69"
    assert r["time"] == "13:05"
    assert r["amount"] == 1500.0


def test_decomposed_sara_am_from_tesseract():
    # Tesseract มักคืน "ำ" เป็น U+0E4D U+0E32
    r, meta = text_parser.parse("จํานวนเงิน\n12,345.50\nไปยัง ร้าน ตัวอย่าง จํากัด")
    assert r["amount"] == 12345.5 and meta["amount_method"] == "keyword"
    assert r["receiver"] == "ร้าน ตัวอย่าง จำกัด"


def test_no_guessing_when_missing():
    r, _ = text_parser.parse("โอนเงินสำเร็จ")
    for f in ["amount", "date", "sender", "receiver", "reference_id", "bank"]:
        assert r[f] is None
        assert f in r["uncertain_fields"]


def test_ambiguous_amount_is_null():
    r, meta = text_parser.parse("จำนวน 100.00 บาท\nยอดโอน 200.00 บาท")
    assert r["amount"] is None and "amount" in r["uncertain_fields"]
    assert meta["amount_method"] == "ambiguous"


def test_finalize_flags_value_not_in_raw():
    r, warnings = finalize({"amount": 999, "sender": "คนที่ไม่มีในภาพ"}, "จำนวน 100.00")
    assert "sender" in r["uncertain_fields"] and "amount" in r["uncertain_fields"]
    assert any("ไม่พบใน raw_text" in w for w in warnings)


def test_image_validation(tmp_path):
    fake = tmp_path / "x.jpg"
    fake.write_text("not an image")
    with pytest.raises(ImageValidationError):
        load_image(fake)
    png_as_jpg = tmp_path / "y.jpg"
    Image.new("RGB", (400, 400), "white").save(png_as_jpg, format="PNG")
    with pytest.raises(ImageValidationError, match="ไม่ตรง"):
        load_image(png_as_jpg)
    bad_ext = tmp_path / "z.gif"
    bad_ext.write_bytes(b"GIF89a")
    with pytest.raises(ImageValidationError, match="รองรับเฉพาะ"):
        load_image(bad_ext)
    ok = tmp_path / "ok.png"
    Image.new("RGB", (400, 600), "white").save(ok)
    assert load_image(ok).mime == "image/png"


def test_gemini_engine_with_fake_client(tmp_path):
    pytest.importorskip("google.genai")
    from slip_ocr.engines.gemini_engine import GeminiEngine

    payload = {
        "bank": "kbank", "transaction_type": "transfer", "amount": "1,500.00",
        "date": "29 พ.ย. 69", "time": "13:05", "sender": "นาย ทดสอบ ตัวอย่าง",
        "receiver": None, "reference_id": "016333130512ATF04321",
        "raw_text": KPLUS_TEXT, "uncertain_fields": [], "date_format_note": "day Thai-month BE-2digit",
        "category": "food",  # key นอก schema ต้องถูกตัดทิ้ง
    }

    class FakeModels:
        def generate_content(self, **kwargs):
            assert kwargs["contents"][0].inline_data.mime_type == "image/png"
            return SimpleNamespace(text=json.dumps(payload, ensure_ascii=False),
                                   usage_metadata=SimpleNamespace(prompt_token_count=1000, candidates_token_count=200))

    img = tmp_path / "s.png"
    Image.new("RGB", (400, 600), "white").save(img)
    out = GeminiEngine(client=SimpleNamespace(models=FakeModels())).run(load_image(img))
    assert out.result["amount"] == 1500.0
    assert out.result["bank"] == "KBANK"
    assert out.result["receiver"] is None and "receiver" in out.result["uncertain_fields"]
    assert "category" not in out.result
    assert out.meta["input_tokens"] == 1000
