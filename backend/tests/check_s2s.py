"""Run from the repo root: .venv/Scripts/python backend/tests/check_s2s.py
Check: S2S sheet parsing (client layout), preview grouping by shop, task + message creation."""
import os, sys, tempfile
from datetime import datetime, timezone, timedelta
sys.stdout.reconfigure(encoding="utf-8")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db").replace("\\", "/")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient
from app.main import app, reminder_sweep, initialize_system_data
from app.database import Base, engine, SessionLocal
from app.models import Account, CAM, Group, Shop, Outbox
from app.services.s2s import google_csv_url, find_uncompetitive, read_table, S2SError

# Layout of the client's sheet: banner rows, header on row 3, prices with thousands separators.
CSV = """,,,,Pricing,,,
,,,,,,,formula
shop_name,tt_item_name,tt_model_name,tts_item link,shp_price,tts_price,Price comp status,Code
Shop ABC,MBD160 Mũ Bảo hiểm,Xanh nhạt,https://shop.tiktok/x,"175,000","169,000",Uncompetitive,1
Shop ABC,2SML Mũ Nồi,Đen_M,https://shop.tiktok/y,"169,000","150,000",Uncompetitive,2
Shop ABC,MC49 Mũ Lông,Trắng sữa,https://shop.tiktok/z,"45,000","45,000",Competitive,3
Shop XYZ,Clearpro Plus,3lit,https://shop.tiktok/w,"319,999","275,999",Uncompetitive,4
Shop XYZ,Clearpro999,3 lit,https://shop.tiktok/v,"319,999","",No status,5
""".encode("utf-8")

# 1. Link conversion and parsing.
assert google_csv_url("https://docs.google.com/spreadsheets/d/AbC_1-2/edit#gid=77") == \
    "https://docs.google.com/spreadsheets/d/AbC_1-2/export?format=csv&gid=77"
try: google_csv_url("https://evil.example/spreadsheets/d/x"); raise AssertionError("non-Google host accepted")
except S2SError: pass
shops, warnings, total = find_uncompetitive(read_table("s.csv", CSV))
assert total == 5 and not warnings, (total, warnings)
assert [(s["shop"], len(s["items"])) for s in shops] == [("Shop ABC", 2), ("Shop XYZ", 1)], shops
assert shops[0]["items"][1] == {"item": "2SML Mũ Nồi", "model": "Đen_M", "shp_price": 169000, "tts_price": 150000}

# 2. Preview suggests the group of a registered shop.
Base.metadata.create_all(bind=engine)
db = SessionLocal(); initialize_system_data(db)
db.add(Account(id="acc", name="A", status="connected")); db.flush()
db.get(CAM, "fixed-kam-01").account_id = "acc"
db.add(Group(id="gA", external_id="extA", name="Nhóm ABC", account_id="acc", cam_id="fixed-kam-01"))
db.add(Group(id="gX", external_id="extX", name="Shop XYZ", account_id="acc", cam_id="fixed-kam-01"))
db.add(Shop(id="sA", name="Shop ABC", group_id="gA"))
db.commit()
client = TestClient(app)
r = client.post("/api/s2s/preview", files={"file": ("s2s.csv", CSV, "text/csv")})
assert r.status_code == 200, r.text
preview = r.json()
assert preview["uncompetitive"] == 3 and [s["group_id"] for s in preview["shops"]] == ["gA", "gX"], preview

# 3. Create one task per shop; the first message lists the SKUs with both prices.
deadline = datetime.now(timezone.utc) + timedelta(days=2)
r = client.post("/api/s2s/tasks", json={"shops": preview["shops"], "deadline": deadline.isoformat()})
assert r.status_code == 200 and len(r.json()["created"]) == 2 and not r.json()["failed"], r.text
reminder_sweep()
s = SessionLocal(); msg = s.query(Outbox).filter(Outbox.thread_id == "extA").one().content; s.close()
assert "2 sản phẩm" in msg and "2SML Mũ Nồi - Đen_M: Shopee 169.000đ, cần ≤ 150.000đ" in msg and "Hạn:" in msg, msg
print("OK: S2S checks passed")
