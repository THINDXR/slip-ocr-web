# ต้นแบบ OCR สลิปโอนเงินธนาคารไทย

ต้นแบบสำหรับ **ทดลองและวัดความแม่นยำ** ในการอ่านรูปสลิปโอนเงินเป็นข้อความและ JSON
มีเว็บแอปสำหรับอัปโหลดรูปแล้วดูผลทันที (ดูหัวข้อ 3.1) ไม่มี database และไม่บันทึกภาพหรือผลลัพธ์

มี 2 วิธีให้เทียบกันด้วยชุดภาพเดียวกัน:

| engine | ทำงานอย่างไร | ภาพออกจากเครื่อง? |
|---|---|---|
| `tesseract` | Tesseract OCR (ภาษาไทย+อังกฤษ) ในเครื่อง → ได้ข้อความดิบ → **rule parser** (regex + คำสำคัญ) แปลงเป็น JSON | ไม่ |
| `gemini` | ส่งภาพให้โมเดล Gemini อ่าน → โมเดลคืนทั้งข้อความดิบและ JSON | **ใช่** ไปยัง Google |

ตอนรัน `evaluate.py` จะมีแถว `gemini+rules` เพิ่มให้อัตโนมัติ (เอาข้อความดิบจาก Gemini มาผ่าน rule parser ตัวเดียวกับ Tesseract) เพื่อดูว่าความต่างมาจาก "การอ่านภาพ" หรือ "การแปลงเป็น JSON"

> ⚠️ **ความเป็นส่วนตัว** ใช้เฉพาะสลิปที่ปกปิดชื่อ เลขบัญชี และ reference ID จริงแล้ว หรือข้อมูลตัวอย่างที่ได้รับอนุญาต
> engine `gemini` จะส่งภาพออกจากเครื่อง และต้องใส่ `--allow-external` ทุกครั้งเพื่อยืนยัน

---

## 1. ติดตั้ง

ต้องใช้ Python 3.10 ขึ้นไป

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**ติดตั้งโปรแกรม Tesseract และชุดภาษาไทย** (แยกจาก pip)

- Ubuntu/Debian: `sudo apt install tesseract-ocr tesseract-ocr-tha`
- macOS: `brew install tesseract tesseract-lang`
- Windows: ติดตั้งจาก UB Mannheim (github.com/UB-Mannheim/tesseract/wiki) แล้วเลือก Thai ตอนติดตั้ง
  ถ้า `tesseract` ไม่อยู่ใน PATH ให้ตั้ง `TESSERACT_CMD` ใน `.env`

ตรวจว่ามีภาษาไทย: `tesseract --list-langs` ต้องเห็น `tha`

## 2. ตั้งค่า API key (เฉพาะ Gemini)

```bash
cp .env.example .env
```

แล้วแก้ `.env` ใส่ `GEMINI_API_KEY=...` (สร้าง key ได้ที่ Google AI Studio)
- key อ่านจาก environment variable เท่านั้น ไม่มี key ในโค้ด
- `.env` อยู่ใน `.gitignore` แล้ว ห้าม commit
- เปลี่ยนรุ่นโมเดลได้ที่ `GEMINI_MODEL` (ค่าเริ่มต้น `gemini-3.7-flash` ตรวจรายชื่อรุ่นปัจจุบันจากหน้า pricing ของ Gemini API ก่อนใช้)

## 3. อ่านสลิป 1 ภาพ

```bash
python -m slip_ocr samples/slip_001.jpg --engine tesseract
python -m slip_ocr samples/slip_001.jpg --engine gemini --allow-external
python -m slip_ocr samples/slip_001.jpg --engine tesseract --with-meta   # ดูรูปแบบวันที่/คำเตือน/ตัวเลือกที่พบ
```

ผลลัพธ์พิมพ์ออกหน้าจอ (stdout) เท่านั้น ไม่บันทึกไฟล์ใด ๆ ตัวอย่าง:

```json
{
  "bank": "KBANK",
  "transaction_type": "transfer",
  "amount": 1500.0,
  "date": "29 พ.ย. 69",
  "time": "13:05",
  "sender": "นาย ทดสอบ ตัวอย่าง",
  "receiver": "น.ส. สมมุติ ข้อมูลปลอม",
  "reference_id": "016333130512ATF04321",
  "raw_text": "...",
  "uncertain_fields": []
}
```

### กติกาของผลลัพธ์

| field | ค่าที่คืน |
|---|---|
| `bank` | รหัส: KBANK, SCB, BBL, KTB, BAY, TTB, GSB, BAAC, UOB, CIMB, KKP, LHB, GHB, TISCO |
| `transaction_type` | transfer, bill_payment, qr_payment, topup, withdrawal (เฉพาะที่เขียนบนสลิป) |
| `amount` | ตัวเลข ไม่มีเครื่องหมายคั่นหลักพัน ไม่ใช่ค่าธรรมเนียม |
| `date` | ตามที่อ่านได้ **ไม่แปลง พ.ศ./ค.ศ.** (ช่องว่างที่ OCR แทรกในชื่อเดือนถูกตัดออก เช่น `พ . ย .` → `พ.ย.`) คำอธิบายรูปแบบวันที่อยู่ใน `--with-meta` และในรายงาน |
| `time` | `HH:MM` หรือ `HH:MM:SS` ไม่รวม "น." |
| `raw_text` | ข้อความ OCR ดิบตามที่ engine อ่านได้ (ไม่แก้ไข) |
| `uncertain_fields` | field ที่เป็น null, กำกวม (เช่นพบหลายค่า) หรือค่าที่ไม่พบใน raw_text |

- อ่านไม่ได้หรือกำกวม → `null` + ใส่ชื่อใน `uncertain_fields` ไม่เดา
- ทุก engine ต้องผ่าน `schema.finalize()` ซึ่งตัด key นอก schema ทิ้ง และ **ตรวจว่าค่าที่ดึงได้ปรากฏใน raw_text จริง** ถ้าไม่พบจะขึ้นคำเตือนและใส่ใน `uncertain_fields` (ช่วยจับกรณีโมเดลเดาหรือแปลงรูปแบบเอง)
- ไม่จัดหมวดหมู่รายจ่าย (นอกขอบเขต OCR)

### การตรวจไฟล์ก่อนประมวลผล
รับเฉพาะ `.jpg .jpeg .png` · ตรวจเนื้อไฟล์จริง (magic bytes) ต้องตรงกับนามสกุล · ขนาดไฟล์ไม่เกิน `SLIP_OCR_MAX_FILE_MB` (ค่าเริ่มต้น 10 MB) · เปิดภาพได้ ไม่เสีย · ด้านสั้นอย่างน้อย 200 px และไม่เกิน 40 ล้านพิกเซล
ภาพถูกอ่านเข้าหน่วยความจำเท่านั้น ไม่คัดลอกไปที่อื่น

## 3.1 ใช้ผ่านเว็บ (อัปโหลดรูปแล้วดูผล)

```bash
pip install -r requirements.txt     # มี flask เพิ่มมา
python -m webapp
```

เปิด **http://127.0.0.1:8000** แล้ว

1. ลากรูปสลิปมาวาง คลิกเลือก หรือกด Ctrl/⌘+V วางรูปจาก clipboard
2. เลือกวิธีอ่าน (เลือกทั้งสองเพื่อเทียบกันได้) ถ้าเลือก Gemini ต้องติ๊กยืนยันการส่งภาพออกนอกเครื่องก่อน
3. กด **อ่านสลิป**

หน้าผลลัพธ์แสดง
- สรุปว่าแยกได้กี่ช่องจาก 8 ช่อง, จำนวนเงิน, เวลาที่ใช้ (และ token ถ้าเป็น Gemini)
- ตารางทุก field พร้อมสถานะ **อ่านได้** / **ไม่แน่ใจ** (อยู่ใน `uncertain_fields`) / **อ่านไม่ได้** (null)
- สำหรับ Gemini: ใต้แต่ละช่องจะบอกว่า rule parser ได้ค่าอะไรจาก raw_text เดียวกัน ถ้าไม่ตรงกัน (เหมือนแถว `gemini+rules` ใน evaluate)
- คำเตือนจาก `finalize()` เช่นค่าที่ไม่พบใน raw_text, ข้อความดิบจาก OCR, ตัวเลือกที่ parser เจอ และ JSON (คัดลอก/ดาวน์โหลดได้)

engine ที่ยังใช้ไม่ได้ (เช่นยังไม่ใส่ `GEMINI_API_KEY` หรือไม่มี Tesseract) จะแสดงเป็นสีเทาพร้อมเหตุผล

**ความปลอดภัย:** ภาพอยู่ในหน่วยความจำเท่านั้น ใช้กฎตรวจไฟล์ชุดเดียวกับ CLI (`image_io.validate_bytes`) ฝั่ง server ตรวจการยืนยันส่งภาพออกนอกเครื่องซ้ำอีกชั้น และเปิดที่ `127.0.0.1` เป็นค่าเริ่มต้น (เปลี่ยนได้ที่ `SLIP_OCR_WEB_HOST` / `SLIP_OCR_WEB_PORT` ใน `.env`) ตัวนี้เป็น Flask development server สำหรับใช้ในเครื่อง/สาธิต ถ้าจะเปิดให้คนอื่นใช้จริงควรรันผ่าน gunicorn/waitress หลัง reverse proxy และเพิ่มระบบล็อกอิน

## 4. วัดความแม่นยำกับหลายภาพ

1. ใส่ภาพสลิป (ที่ปกปิดข้อมูลแล้ว) ในโฟลเดอร์ `samples/`
2. คัดลอก `ground_truth/ground_truth.template.csv` เป็น `ground_truth/ground_truth.csv` แล้วกรอกคำตอบจริงทีละภาพ
   - เปิดด้วย Excel/Google Sheets ได้ (ไฟล์เป็น UTF-8)
   - กรอกตามที่เห็นบนสลิป เช่นวันที่ `29 พ.ย. 69` ไม่ต้องแปลงปี
   - **ช่องว่าง = มองไม่เห็นบนสลิป** (ระบบที่ถูกต้องต้องคืน null)
   - `amount` กรอกเป็นตัวเลข `1500.00` หรือ `1,500.00` ก็ได้
   - `bank` / `transaction_type` ใช้รหัสตามตารางด้านบน
3. รัน

```bash
# เฉพาะในเครื่อง
python evaluate.py --images samples --ground-truth ground_truth/ground_truth.csv --engines tesseract

# เทียบทั้งสองวิธี (ภาพถูกส่งไป Google)
python evaluate.py --images samples --ground-truth ground_truth/ground_truth.csv \
    --engines tesseract,gemini --allow-external
```

ได้ `results/report.md` ที่มี
- exact match rate แยก field: amount, date, bank, sender, receiver, reference_id (+ time, transaction_type)
- จำนวนข้อผิดพลาดแยกประเภท
  - **read** อ่านภาพผิด: ค่าที่ถูกไม่ปรากฏใน raw_text เลย
  - **parse** แปลงเป็น JSON ผิด: raw_text มีค่าที่ถูก แต่ดึงออกมาผิดหรือไม่ได้
  - **extra** ground truth ว่าง แต่ระบบใส่ค่า (สัญญาณของการเดา)
- กรณีที่ผิดทุกกรณี พร้อมค่าจริง ค่าที่ระบบได้ และ OCR ดิบ
- เวลาเฉลี่ยต่อภาพ และ token ที่ใช้ (Gemini)

ถ้ายังไม่มีภาพหรือ ground truth รายงานจะเขียนว่า **"ยังวัดผลไม่ได้"** ไม่มีการสร้างตัวเลข

> `results/` มีข้อความจากสลิป อยู่ใน `.gitignore` แล้ว ลบทิ้งเมื่อไม่ใช้

### ทดสอบว่าโค้ดทำงาน (ไม่ใช่วัดความแม่นยำ)

```bash
python -m pytest -q                                   # unit test ไม่ต้องใช้ key
python tests/make_synthetic_slips.py --out synthetic_samples
python evaluate.py --images synthetic_samples --ground-truth synthetic_samples/ground_truth.csv --out results_synthetic
```
ภาพสังเคราะห์เป็นตัวหนังสือบนพื้นขาว ง่ายกว่าสลิปจริงมาก ห้ามใช้ผลชุดนี้เป็นตัวเลขความแม่นยำ

---

## 5. เปรียบเทียบสองวิธี (ก่อนทดสอบจริง)

ส่วนนี้คือคุณสมบัติที่ทราบล่วงหน้า **ไม่ใช่ผลความแม่นยำ** ให้ตัดสินจาก `results/report.md` ที่รันกับภาพของคุณเอง

### Tesseract + rule parser
- **ข้อดี:** ฟรี, ทำงานในเครื่องทั้งหมด (ภาพไม่ออกไปไหน), ผลเหมือนเดิมทุกครั้ง, แยกขั้นอ่านภาพกับขั้นแปลงข้อมูลได้ชัด
- **ข้อจำกัด:** อักษรไทยผิดง่ายเมื่อภาพเล็ก/เบลอ/มีพื้นหลังลาย, ไม่เข้าใจ layout (เช่นสลิปที่ใช้ลูกศรแทนคำว่า "จาก/ไปยัง" ทำให้หาผู้โอน/ผู้รับไม่เจอ), แยกโลโก้ธนาคารไม่ได้, rule parser ต้องปรับตามรูปแบบสลิปแต่ละธนาคาร
- **ปัญหาที่พบแล้วตอนทดสอบ:** Tesseract คืน "ำ" เป็น ํ+า (2 ตัวอักษร) ทำให้ค้น "จำนวน" ไม่เจอ แก้แล้วด้วย `schema.normalize_text()`
- **ค่าใช้จ่าย:** ไม่มี (นอกจากเครื่องที่ใช้รัน)
- **การเก็บข้อมูล:** ไม่มีการส่งออก โปรแกรมนี้ไม่บันทึกภาพหรือข้อความ ยกเว้นไฟล์รายงานที่คุณสั่งให้สร้าง

### Gemini API
- **ข้อดี:** อ่าน layout และโลโก้ได้, ทนต่อภาพคุณภาพต่ำได้ดีกว่า OCR ทั่วไป (ต้องยืนยันด้วยการทดสอบ), ไม่ต้องเขียนกฎแยกธนาคาร
- **ข้อจำกัด:** ภาพออกจากเครื่อง, ผลอาจต่างกันเล็กน้อยระหว่างการรัน, **อาจเติมหรือ "แก้" ค่าเอง** (เช่นเปลี่ยน 69 เป็น 2569) จึงมีการตรวจค่ากับ raw_text และแถว `gemini+rules` ให้เทียบ, raw_text มาจากโมเดลเดียวกัน จึงไม่ใช่ OCR อิสระ, ต้องมีอินเทอร์เน็ต, มี rate limit
- **ค่าใช้จ่าย:** มี free tier; แบบเสียเงินคิดตาม token ราคาเปลี่ยนบ่อยและมีโปรโมชันช่วงสั้น ตรวจที่ ai.google.dev/gemini-api/docs/pricing ก่อนใช้ ประเมินค่าใช้จ่ายจริงได้จาก token เฉลี่ยในรายงาน × ราคาต่อ token ของรุ่นที่ใช้
- **การเก็บข้อมูล (ตามเงื่อนไขของ Google ณ ตอนเขียน ตรวจเวอร์ชันล่าสุดเสมอ):**
  - free tier (Unpaid Services): Google อาจใช้ข้อมูลเพื่อปรับปรุงผลิตภัณฑ์ และอาจมีคนตรวจอ่าน input/output **ห้ามส่งข้อมูลส่วนตัวจริง**
  - แบบเสียเงิน (Paid Services): Google ไม่ใช้ข้อมูลปรับปรุงผลิตภัณฑ์ แต่เก็บ log ไว้ระยะหนึ่งเพื่อตรวจการใช้งานผิดนโยบาย
  - ข้อมูลผู้ใช้ใน EEA/สวิตเซอร์แลนด์/สหราชอาณาจักรใช้เงื่อนไขแบบเสียเงินเสมอ

### ตัวเลือกที่ยังไม่ได้ทำ: Azure Document Intelligence (Read model)
- คิดเงินตามจำนวนหน้า มี free tier รายเดือน ภาพถูกส่งไป Microsoft
- เหมาะเป็น engine ที่ 3 เพราะเป็น OCR แท้ (ไม่สร้าง JSON เอง) จึงใช้ rule parser ตัวเดียวกับ Tesseract ได้และเทียบขั้นอ่านภาพได้ตรงกว่า
- ตรวจรายการภาษาที่รองรับ ราคา และนโยบายเก็บข้อมูลจากเอกสาร Microsoft ก่อนใช้

---

## 6. โครงสร้างโปรเจกต์

```
slip_ocr/
  schema.py            schema, normalize อักษรไทย, finalize() กติกากลาง
  image_io.py          ตรวจชนิด/ขนาดไฟล์ (load_image จาก path, validate_bytes จากไฟล์อัปโหลด)
  text_parser.py       raw text -> JSON ด้วยกฎ (ใช้กับ engine ที่เป็น OCR ล้วน)
  engines/
    base.py            interface Engine
    tesseract_engine.py
    gemini_engine.py
    __init__.py        registry ENGINES
  cli.py               python -m slip_ocr
webapp/
  app.py               เว็บ (Flask): /api/engines, /api/ocr
  static/index.html    หน้าอัปโหลดและแสดงผล
evaluate.py            ทดสอบหลายภาพ + รายงาน
ground_truth/ground_truth.template.csv
tests/                 unit test + ตัวสร้างสลิปสังเคราะห์
```

## 7. เพิ่ม OCR engine ตัวอื่น

1. สร้างไฟล์ `slip_ocr/engines/azure_engine.py`

```python
import os
from .. import text_parser
from .base import Engine, EngineOutput

class AzureEngine(Engine):
    name = "azure"
    sends_image_externally = True     # ต้องใช้ --allow-external
    model_structured = False          # OCR ล้วน -> ใช้ rule parser

    def __init__(self):
        from azure.ai.documentintelligence import DocumentIntelligenceClient
        from azure.core.credentials import AzureKeyCredential
        self.client = DocumentIntelligenceClient(
            os.environ["AZURE_DI_ENDPOINT"], AzureKeyCredential(os.environ["AZURE_DI_KEY"]))

    def run(self, image):
        poller = self.client.begin_analyze_document("prebuilt-read", body=image.data)
        raw = poller.result().content
        result, meta = text_parser.parse(raw)
        return EngineOutput(result=result, meta={**meta, "engine": self.name})
```

2. เพิ่มใน `slip_ocr/engines/__init__.py`:
   `"azure": "slip_ocr.engines.azure_engine:AzureEngine",`
3. เพิ่มตัวแปรใน `.env.example` (ค่าว่าง) และ library ใน `requirements.txt`
4. รัน `evaluate.py --engines tesseract,gemini,azure --allow-external` กับชุดภาพเดิม

กฎสำหรับ engine ใหม่: คืนค่าผ่าน `schema.finalize()` หรือ `text_parser.parse()` เสมอ, ตั้ง `sends_image_externally` ให้ถูก, ห้ามบันทึกภาพลงดิสก์

ตรวจโค้ดตัวอย่าง Azure กับเอกสาร SDK ล่าสุดก่อนใช้ เพราะชื่อ argument อาจเปลี่ยนตามเวอร์ชัน
