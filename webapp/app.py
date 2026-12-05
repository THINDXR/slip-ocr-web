"""เว็บแอปสำหรับอัปโหลดรูปสลิปแล้วดูว่าระบบอ่านแยกข้อมูลอะไรได้บ้าง

รัน:  python -m webapp            แล้วเปิด http://127.0.0.1:8000

- ใช้ engine ชุดเดียวกับ CLI (slip_ocr.engines) และผ่าน schema.finalize() เหมือนเดิม
- ภาพที่อัปโหลดอยู่ในหน่วยความจำเท่านั้น ไม่บันทึกลงดิสก์ ไม่เก็บผลลัพธ์
- engine ที่ส่งภาพออกนอกเครื่อง (gemini) ต้องติ๊กยืนยันทุกครั้ง (ตรวจฝั่ง server ด้วย)
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

from slip_ocr import text_parser
from slip_ocr.common import load_env
from slip_ocr.engines import ENGINES, create_engine, get_engine_class
from slip_ocr.image_io import ImageValidationError, max_bytes, validate_bytes

STATIC_DIR = Path(__file__).resolve().parent / "static"

load_env()
app = Flask(__name__, static_folder=None)
# กันไฟล์ใหญ่ตั้งแต่ระดับ HTTP (เผื่อพื้นที่ให้ส่วนหัว multipart อีก 1 MB)
app.config["MAX_CONTENT_LENGTH"] = max_bytes() + 1024 * 1024

_engines: dict[str, Any] = {}
_engine_errors: dict[str, str] = {}
_lock = threading.Lock()


def _get_engine(name: str):
    """สร้าง engine ครั้งแรกที่ใช้ แล้วเก็บไว้ใช้ซ้ำ (การสร้าง Tesseract/Gemini client มีต้นทุน)"""
    with _lock:
        if name in _engines:
            return _engines[name]
        engine = create_engine(name)  # อาจ raise RuntimeError ถ้ายังไม่ได้ติดตั้ง/ตั้งค่า
        _engines[name] = engine
        _engine_errors.pop(name, None)
        return engine


def _engine_status(name: str) -> dict[str, Any]:
    cls = get_engine_class(name)
    info: dict[str, Any] = {
        "name": name,
        "external": bool(cls.sends_image_externally),
        "model_structured": bool(cls.model_structured),
        "ready": False,
        "error": None,
    }
    try:
        engine = _get_engine(name)
        info["ready"] = True
        if getattr(engine, "model", None):
            info["model"] = engine.model
    except Exception as exc:  # noqa: BLE001
        info["error"] = str(exc)
    return info


def _run_one(name: str, image) -> dict[str, Any]:
    out: dict[str, Any] = {"engine": name, "ok": False}
    try:
        engine = _get_engine(name)
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"เตรียม engine ไม่ได้: {exc}"
        return out
    t0 = time.perf_counter()
    try:
        res = engine.run(image)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
        return out
    out.update(
        ok=True,
        result=res.result,
        meta=res.meta,
        seconds=round(time.perf_counter() - t0, 2),
    )
    # engine ที่สร้าง JSON เอง (เช่น gemini): ลองเอา raw_text มาผ่าน rule parser ด้วย
    # เพื่อดูว่าความต่างมาจาก "การอ่านภาพ" หรือ "การแปลงเป็น JSON" (เหมือนแถว gemini+rules ใน evaluate.py)
    if getattr(engine, "model_structured", False) and res.result.get("raw_text"):
        rules_result, rules_meta = text_parser.parse(res.result["raw_text"])
        out["rules_on_raw"] = {"result": rules_result, "meta": rules_meta}
    return out


@app.get("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/static/<path:filename>")
def static_files(filename: str):
    return send_from_directory(STATIC_DIR, filename)


@app.get("/api/engines")
def api_engines():
    return jsonify(
        {
            "engines": [_engine_status(n) for n in ENGINES],
            "max_file_mb": round(max_bytes() / 1024 / 1024, 1),
        }
    )


@app.post("/api/ocr")
def api_ocr():
    file = request.files.get("image")
    if file is None or not file.filename:
        return jsonify({"error": "ยังไม่ได้เลือกไฟล์ภาพ"}), 400

    names = [n.strip() for n in request.form.getlist("engines") if n.strip()]
    if not names:
        names = ["tesseract"]
    unknown = [n for n in names if n not in ENGINES]
    if unknown:
        return jsonify({"error": f"ไม่รู้จัก engine {unknown}"}), 400

    allow_external = request.form.get("allow_external") in {"1", "true", "on", "yes"}
    blocked = [n for n in names if get_engine_class(n).sends_image_externally and not allow_external]
    if blocked:
        return jsonify(
            {
                "error": (
                    f"engine {blocked} ส่งภาพออกนอกเครื่อง ต้องติ๊กยืนยันก่อน "
                    "(ใช้เฉพาะสลิปที่ปกปิดข้อมูลแล้ว หรือข้อมูลตัวอย่าง)"
                )
            }
        ), 400

    data = file.read()  # อยู่ในหน่วยความจำเท่านั้น
    try:
        image = validate_bytes(data, file.filename)
    except ImageValidationError as exc:
        return jsonify({"error": f"ไฟล์ไม่ผ่านการตรวจ: {exc}"}), 400

    return jsonify(
        {
            "file": {
                "name": image.name,
                "mime": image.mime,
                "width": image.width,
                "height": image.height,
                "kb": round(len(image.data) / 1024, 1),
            },
            "runs": [_run_one(n, image) for n in names],
        }
    )


@app.post("/api/parse")
def api_parse():
    """รับข้อความที่ OCR ใน browser (tesseract.js) อ่านได้ แล้วแยกข้อมูลด้วย rule parser ชุดเดียวกัน
    ใช้เมื่อ server ไม่มีโปรแกรม tesseract (เช่นบน Vercel) ภาพไม่ถูกส่งมา มีแต่ข้อความ"""
    body = request.get_json(silent=True) or {}
    raw = body.get("raw_text")
    if not isinstance(raw, str):
        return jsonify({"error": "ต้องส่ง raw_text เป็นข้อความ"}), 400
    if len(raw) > 50_000:
        return jsonify({"error": "ข้อความยาวเกินไป"}), 400
    t0 = time.perf_counter()
    result, meta = text_parser.parse(raw)
    meta.update({"engine": "tesseract", "ocr": "tesseract.js (browser)"})
    return jsonify({"engine": "tesseract", "ok": True, "result": result, "meta": meta,
                    "seconds": round(time.perf_counter() - t0, 2)})


@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": f"ไฟล์ใหญ่เกิน {max_bytes() / 1024 / 1024:.0f} MB"}), 413


def main() -> None:
    host = os.environ.get("SLIP_OCR_WEB_HOST") or "127.0.0.1"
    port = int(os.environ.get("SLIP_OCR_WEB_PORT") or 8000)
    print(f"เปิดเว็บที่ http://{host}:{port}  (กด Ctrl+C เพื่อหยุด)")
    app.run(host=host, port=port, debug=False, threaded=True)
