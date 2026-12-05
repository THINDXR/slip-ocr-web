"""ทดสอบหลายภาพกับทุก engine แล้วเทียบกับ ground truth ที่ผู้ใช้กรอกเอง

ตัวอย่าง:
    python evaluate.py --images samples --ground-truth ground_truth/ground_truth.csv --engines tesseract
    python evaluate.py --images samples --ground-truth ground_truth/ground_truth.csv \
        --engines tesseract,gemini --allow-external

ผลลัพธ์ (เขียนลง --out เท่านั้น ค่าเริ่มต้น results/ ซึ่งอยู่ใน .gitignore):
    report.md          รายงาน exact match แยก field + กรณีที่ผิดพร้อม OCR ดิบ
    predictions.json   ผลดิบของทุก engine ทุกภาพ (มีข้อความ OCR -> ลบทิ้งเมื่อไม่ใช้แล้ว)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from slip_ocr import text_parser
from slip_ocr.common import check_external_allowed, load_env
from slip_ocr.engines import ENGINES, create_engine
from slip_ocr.image_io import ALLOWED_EXT, ImageValidationError, load_image
from slip_ocr.schema import FIELDS, compact, normalize_text, parse_amount, value_in_raw

REQUIRED_FIELDS = ["amount", "date", "bank", "sender", "receiver", "reference_id"]
EXTRA_FIELDS = ["time", "transaction_type"]
EVAL_FIELDS = REQUIRED_FIELDS + EXTRA_FIELDS

ERROR_LABELS = {
    "read": "อ่านภาพผิด (ค่าที่ถูกไม่ปรากฏใน raw text)",
    "parse": "แปลงเป็น JSON ผิด (raw text มีค่าที่ถูก แต่ดึงผิด/ไม่ได้)",
    "extra": "ใส่ค่าเกิน (ground truth ว่าง แต่ระบบใส่ค่า)",
    "engine_error": "engine ทำงานล้มเหลว",
}


# ------------------------------------------------------------------ ground truth
def load_ground_truth(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = {"file", *FIELDS} - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"ground truth ขาดคอลัมน์: {sorted(missing)}")
        for line_no, row in enumerate(reader, start=2):
            name = (row.get("file") or "").strip()
            if not name or name.startswith("#"):
                continue
            gt: dict[str, Any] = {}
            for fld in FIELDS:
                v = (row.get(fld) or "").strip()
                gt[fld] = v or None
            if gt["amount"] is not None:
                amt = parse_amount(gt["amount"])
                if amt is None:
                    sys.exit(f"ground truth บรรทัด {line_no}: amount '{gt['amount']}' ไม่ใช่ตัวเลข")
                gt["amount"] = amt
            if gt["bank"]:
                gt["bank"] = gt["bank"].upper()
            if gt["transaction_type"]:
                gt["transaction_type"] = gt["transaction_type"].lower()
            rows[name] = gt
    return rows


# ------------------------------------------------------------------ เทียบค่า
def norm(v: Any) -> str:
    return " ".join(normalize_text(str(v)).split())


def is_match(field: str, gt: Any, pred: Any) -> bool:
    if gt is None or pred is None:
        return gt is None and pred is None
    if field == "amount":
        return abs(float(gt) - float(pred)) < 0.005
    return norm(gt) == norm(pred)


def gt_visible_in_raw(field: str, gt: Any, raw: str) -> bool:
    if field == "bank":
        return any(compact(k) in compact(raw) for k in text_parser.BANK_KEYWORDS.get(gt, []))
    if field == "transaction_type":
        kws = dict(text_parser.TXN_KEYWORDS).get(gt, [])
        return any(compact(k) in compact(raw) for k in kws)
    return value_in_raw(field, gt, raw)


def classify(field: str, gt: Any, pred: Any, raw: str) -> str:
    if gt is None:
        return "extra"
    return "parse" if gt_visible_in_raw(field, gt, raw) else "read"


# ------------------------------------------------------------------ รัน
def run_all(images_dir: Path, gt: dict[str, dict], engine_names: list[str]) -> dict[str, dict[str, Any]]:
    """คืน {variant_name: {file: record}}"""
    runs: dict[str, dict[str, Any]] = {}
    files = []
    for name in gt:
        p = images_dir / name
        if not p.exists():
            print(f"ข้าม {name}: ไม่พบไฟล์ใน {images_dir}", file=sys.stderr)
            continue
        files.append(p)
    extra = sorted(
        p.name for p in images_dir.iterdir() if p.suffix.lower() in ALLOWED_EXT and p.name not in gt
    ) if images_dir.is_dir() else []
    if extra:
        print(f"ภาพที่ไม่มี ground truth (ไม่นำมาวัด): {extra}", file=sys.stderr)

    for ename in engine_names:
        try:
            engine = create_engine(ename)
        except RuntimeError as exc:
            print(f"ข้าม engine '{ename}': {exc}", file=sys.stderr)
            continue
        runs[ename] = {}
        rules_variant = f"{ename}+rules" if engine.model_structured else None
        if rules_variant:
            runs[rules_variant] = {}
        for p in files:
            print(f"[{ename}] {p.name}", file=sys.stderr)
            try:
                img = load_image(p)
                t0 = time.perf_counter()
                out = engine.run(img)
                secs = time.perf_counter() - t0
                runs[ename][p.name] = {"result": out.result, "meta": out.meta, "seconds": secs}
                if rules_variant:
                    r2, m2 = text_parser.parse(out.result["raw_text"])
                    runs[rules_variant][p.name] = {"result": r2, "meta": m2, "seconds": None}
            except (ImageValidationError, Exception) as exc:  # noqa: BLE001
                rec = {"error": f"{type(exc).__name__}: {exc}"}
                runs[ename][p.name] = rec
                if rules_variant:
                    runs[rules_variant][p.name] = rec
    return runs


def score(runs: dict[str, dict], gt: dict[str, dict]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for variant, recs in runs.items():
        per_field = {f: {"correct": 0, "n": 0, "read": 0, "parse": 0, "extra": 0, "engine_error": 0} for f in EVAL_FIELDS}
        cases = []
        for fname, rec in recs.items():
            truth = gt[fname]
            for f in EVAL_FIELDS:
                s = per_field[f]
                s["n"] += 1
                if "error" in rec:
                    s["engine_error"] += 1
                    continue
                pred = rec["result"][f]
                if is_match(f, truth[f], pred):
                    s["correct"] += 1
                    continue
                kind = classify(f, truth[f], pred, rec["result"]["raw_text"])
                s[kind] += 1
                cases.append({"file": fname, "field": f, "truth": truth[f], "pred": pred, "kind": kind})
        secs = [r["seconds"] for r in recs.values() if r.get("seconds") is not None]
        tokens_in = [r["meta"].get("input_tokens") for r in recs.values() if "meta" in r and r["meta"].get("input_tokens")]
        tokens_out = [r["meta"].get("output_tokens") for r in recs.values() if "meta" in r and r["meta"].get("output_tokens")]
        summary[variant] = {
            "per_field": per_field,
            "cases": cases,
            "n_images": len(recs),
            "n_errors": sum(1 for r in recs.values() if "error" in r),
            "avg_seconds": sum(secs) / len(secs) if secs else None,
            "avg_input_tokens": sum(tokens_in) / len(tokens_in) if tokens_in else None,
            "avg_output_tokens": sum(tokens_out) / len(tokens_out) if tokens_out else None,
        }
    return summary


# ------------------------------------------------------------------ รายงาน
def pct(c: int, n: int) -> str:
    return f"{c}/{n} ({100 * c / n:.1f}%)" if n else "-"


def md_escape(v: Any) -> str:
    return "`null`" if v is None else str(v).replace("|", "\\|")


def write_report(path: Path, summary: dict, runs: dict, gt: dict, args: argparse.Namespace) -> None:
    L: list[str] = []
    L.append("# รายงานผลทดสอบ OCR สลิปโอนเงิน\n")
    L.append(f"- เวลารัน: {datetime.now().isoformat(timespec='seconds')}")
    L.append(f"- โฟลเดอร์ภาพ: `{args.images}`  ground truth: `{args.ground_truth}`")
    L.append(f"- engine: {', '.join(summary) or '-'}")
    L.append("- การเทียบ: exact match หลังรวมช่องว่างซ้ำเป็นช่องเดียวและ normalize อักษรไทยที่หน้าตาเหมือนกัน "
             "(เช่น ํา -> ำ) (amount เทียบเป็นตัวเลข); "
             "ground truth ว่าง = คาดว่าระบบต้องคืน null\n")

    n_images = max((s["n_images"] for s in summary.values()), default=0)
    if n_images == 0:
        L.append("## ผล\n\n**ยังวัดผลไม่ได้** — ไม่มีภาพที่มีทั้งไฟล์และ ground truth\n")
        path.write_text("\n".join(L), encoding="utf-8")
        return
    if n_images < 30:
        L.append(f"> ⚠️ ใช้เพียง {n_images} ภาพ ตัวเลขด้านล่างยังแกว่งได้มาก "
                 "(ผิด/ถูก 1 ภาพเปลี่ยนผลหลายเปอร์เซ็นต์) ใช้ดูแนวโน้มเท่านั้น\n")

    L.append("## Exact match rate แยกตาม field\n")
    header = "| field | " + " | ".join(summary) + " |"
    L += [header, "|" + "---|" * (len(summary) + 1)]
    for f in EVAL_FIELDS:
        tag = "" if f in REQUIRED_FIELDS else " (เพิ่มเติม)"
        cells = [pct(s["per_field"][f]["correct"], s["per_field"][f]["n"]) for s in summary.values()]
        L.append(f"| {f}{tag} | " + " | ".join(cells) + " |")

    L.append("\n## ประเภทความผิดพลาด (นับเป็นจำนวน field)\n")
    L.append("| engine | field | อ่านภาพผิด | แปลง JSON ผิด | ใส่ค่าเกิน | engine ล้มเหลว |")
    L.append("|---|---|---|---|---|---|")
    for v, s in summary.items():
        for f in EVAL_FIELDS:
            pf = s["per_field"][f]
            if pf["n"] - pf["correct"]:
                L.append(f"| {v} | {f} | {pf['read']} | {pf['parse']} | {pf['extra']} | {pf['engine_error']} |")
    L.append("\nนิยาม: " + "; ".join(f"**{k}** = {t}" for k, t in ERROR_LABELS.items()))
    L.append("\nหมายเหตุ: สำหรับ engine ที่โมเดลสร้างทั้ง raw_text และ JSON ในคำขอเดียว (เช่น gemini) "
             "raw_text ไม่ใช่ OCR อิสระ การแยกประเภทจึงเป็นค่าประมาณ แถว `<engine>+rules` "
             "คือการเอา raw_text ของโมเดลมาผ่าน rule parser ตัวเดียวกับ tesseract เพื่อเทียบขั้นแปลงข้อมูล\n")

    L.append("## เวลาและการใช้ token\n")
    L.append("| engine | ภาพ | ล้มเหลว | เวลาเฉลี่ย/ภาพ (วินาที) | input tokens เฉลี่ย | output tokens เฉลี่ย |")
    L.append("|---|---|---|---|---|---|")
    for v, s in summary.items():
        fmt = lambda x, d=1: "-" if x is None else f"{x:.{d}f}"  # noqa: E731
        L.append(f"| {v} | {s['n_images']} | {s['n_errors']} | {fmt(s['avg_seconds'], 2)} | "
                 f"{fmt(s['avg_input_tokens'], 0)} | {fmt(s['avg_output_tokens'], 0)} |")

    L.append("\n## กรณีที่อ่านผิด\n")
    for v, s in summary.items():
        L.append(f"### {v}\n")
        if not s["cases"] and not s["n_errors"]:
            L.append("ไม่มีกรณีผิด\n")
            continue
        by_file: dict[str, list] = {}
        for c in s["cases"]:
            by_file.setdefault(c["file"], []).append(c)
        for fname, rec in runs[v].items():
            if "error" in rec:
                L.append(f"- **{fname}**: engine ล้มเหลว — `{rec['error']}`")
        for fname, cs in by_file.items():
            rec = runs[v][fname]
            L.append(f"**{fname}**\n")
            L.append("| field | ground truth | ระบบได้ | ประเภท |")
            L.append("|---|---|---|---|")
            for c in cs:
                L.append(f"| {c['field']} | {md_escape(c['truth'])} | {md_escape(c['pred'])} | {c['kind']} |")
            df = rec.get("meta", {}).get("date_format")
            if df:
                L.append(f"\nรูปแบบวันที่ที่ระบบเห็น: {df}")
            for w in rec.get("meta", {}).get("warnings", []):
                L.append(f"\n- คำเตือน: {w}")
            raw = rec["result"]["raw_text"]
            L.append("\n<details><summary>OCR ดิบ</summary>\n\n```text\n" + raw.strip() + "\n```\n</details>\n")

    L.append("## ข้อจำกัดของการวัดนี้\n")
    L.append("- ผลขึ้นกับชุดภาพที่ใช้ (ธนาคาร, แอป, ความคมชัด, การปกปิดข้อมูล) ไม่ควรนำไปสรุปกับสลิปทั่วไปโดยตรง")
    L.append("- exact match เข้มงวด: ช่องว่าง/จุดต่างกันนับว่าผิด ดูรายการผิดด้านบนก่อนสรุป")
    L.append("- ground truth กรอกโดยคน อาจมีผิดได้ ควรตรวจกรณีที่ทุก engine ผิดเหมือนกัน")
    L.append("- ผลของโมเดลภาษา (Gemini) อาจต่างกันเล็กน้อยระหว่างการรัน แม้ตั้ง temperature=0")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="ทดสอบ OCR หลายภาพและวัด exact match แยก field")
    ap.add_argument("--images", required=True, type=Path)
    ap.add_argument("--ground-truth", required=True, type=Path)
    ap.add_argument("--engines", default="tesseract", help=f"คั่นด้วย comma จาก: {', '.join(ENGINES)}")
    ap.add_argument("--allow-external", action="store_true", help="ยืนยันให้ส่งภาพออกนอกเครื่อง")
    ap.add_argument("--out", type=Path, default=Path("results"))
    args = ap.parse_args()

    load_env()
    engine_names = [e.strip() for e in args.engines.split(",") if e.strip()]
    for e in engine_names:
        if e not in ENGINES:
            sys.exit(f"ไม่รู้จัก engine '{e}'")
    check_external_allowed(engine_names, args.allow_external)

    gt = load_ground_truth(args.ground_truth) if args.ground_truth.exists() else {}
    if not gt:
        print("ไม่มีข้อมูล ground truth -> ยังวัดผลไม่ได้", file=sys.stderr)

    runs = run_all(args.images, gt, engine_names) if gt else {}
    summary = score(runs, gt)

    args.out.mkdir(parents=True, exist_ok=True)
    report = args.out / "report.md"
    write_report(report, summary, runs, gt, args)
    (args.out / "predictions.json").write_text(
        json.dumps(runs, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(f"เขียนรายงาน: {report}", file=sys.stderr)
    print(f"ไฟล์ใน {args.out}/ มีข้อความ OCR จากสลิป ลบทิ้งเมื่อไม่ใช้แล้ว", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
