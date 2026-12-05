"""ทดสอบเว็บแอป (ไม่ต้องใช้ Tesseract หรือ API key):  python -m pytest -q"""

import io
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("flask")

from slip_ocr.engines.base import Engine, EngineOutput  # noqa: E402
from slip_ocr.schema import finalize  # noqa: E402
from webapp import app as webapp  # noqa: E402

RAW = "โอนเงินสำเร็จ\n29 พ.ย. 69 13:05 น.\nจำนวน: 1,500.00 บาท\n"


def _png(w=400, h=600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
    return buf.getvalue()


class FakeLocal(Engine):
    name = "tesseract"

    def run(self, image):
        result, warnings = finalize({"amount": "1,500.00", "date": "29 พ.ย. 69"}, RAW)
        return EngineOutput(result=result, meta={"warnings": warnings})


class FakeModel(Engine):
    name = "gemini"
    sends_image_externally = True
    model_structured = True

    def run(self, image):
        # โมเดล "แปลงปี" เอง -> ต้องถูกจับว่าไม่พบใน raw_text
        result, warnings = finalize({"amount": 1500, "date": "29 พ.ย. 2569"}, RAW)
        return EngineOutput(result=result, meta={"warnings": warnings})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(webapp, "_engines", {"tesseract": FakeLocal(), "gemini": FakeModel()})
    webapp.app.config["TESTING"] = True
    return webapp.app.test_client()


def _post(client, data=None, filename="slip.png", **form):
    payload = {"image": (io.BytesIO(data if data is not None else _png()), filename), **form}
    return client.post("/api/ocr", data=payload, content_type="multipart/form-data")


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "อ่านสลิป".encode() in r.data


def test_engines_listed(client):
    d = client.get("/api/engines").get_json()
    names = {e["name"]: e for e in d["engines"]}
    assert names["tesseract"]["ready"] and not names["tesseract"]["external"]
    assert names["gemini"]["external"]


def test_ocr_local(client):
    r = _post(client, engines="tesseract")
    assert r.status_code == 200
    run = r.get_json()["runs"][0]
    assert run["ok"] and run["result"]["amount"] == 1500.0
    assert "sender" in run["result"]["uncertain_fields"]


def test_external_needs_consent(client):
    r = _post(client, engines="gemini")
    assert r.status_code == 400 and "ยืนยัน" in r.get_json()["error"]


def test_external_with_consent_and_rules_comparison(client):
    r = _post(client, engines=["tesseract", "gemini"], allow_external="1")
    runs = {x["engine"]: x for x in r.get_json()["runs"]}
    g = runs["gemini"]
    assert "date" in g["result"]["uncertain_fields"]  # 2569 ไม่อยู่ใน raw_text
    assert g["rules_on_raw"]["result"]["date"] == "29 พ.ย. 69"


def test_rejects_wrong_content(client):
    r = _post(client, data=b"not an image", filename="slip.png")
    assert r.status_code == 400 and "magic bytes" in r.get_json()["error"]


def test_rejects_extension_mismatch(client):
    r = _post(client, filename="slip.jpg")
    assert r.status_code == 400


def test_rejects_tiny_image(client):
    r = _post(client, data=_png(100, 100))
    assert r.status_code == 400 and "เล็กเกินไป" in r.get_json()["error"]


def test_unknown_engine(client):
    assert _post(client, engines="nope").status_code == 400


def test_parse_endpoint_runs_rules_on_text(client):
    r = client.post("/api/parse", json={"raw_text": RAW})
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] and d["engine"] == "tesseract"
    assert d["result"]["amount"] == 1500 and d["result"]["raw_text"] == RAW


def test_parse_endpoint_rejects_bad_input(client):
    assert client.post("/api/parse", json={"raw_text": 5}).status_code == 400
    assert client.post("/api/parse", json={"raw_text": "x" * 50_001}).status_code == 400
