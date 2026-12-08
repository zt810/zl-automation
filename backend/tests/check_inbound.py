"""Run from the repo root: .venv/Scripts/python backend/tests/check_inbound.py
Check: messages from private chats and inactive/unknown groups are not stored; active groups are."""
import os, sys, tempfile
sys.stdout.reconfigure(encoding="utf-8")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db").replace("\\", "/")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient
from app.main import app, initialize_system_data
from app.config import settings
from app.database import Base, engine, SessionLocal
from app.models import Account, ActivityLog, Conversation, Group, Message

Base.metadata.create_all(bind=engine)
db = SessionLocal(); initialize_system_data(db)
db.add(Account(id="acc", name="A", status="connected"))
db.add(Group(id="on", external_id="ext-on", name="Shop group", account_id="acc", cam_id="fixed-kam-01"))
db.add(Group(id="off", external_id="ext-off", name="Family", account_id="acc", cam_id="fixed-kam-01", is_active=False))
db.commit(); db.close()
client = TestClient(app)

def send(thread_id, thread_type="group"):
    r = client.post("/api/internal/events/message", headers={"X-Gateway-Key": settings.gateway_secret},
                    json={"account_id": "acc", "thread_id": thread_id, "thread_type": thread_type, "content": "hello", "sender_id": "u1"})
    assert r.status_code == 200, r.text
    return r.json()

assert send("friend-uid", "user").get("ignored")   # private chat
assert send("ext-off").get("ignored")               # inactive (personal) group
assert send("ext-unknown").get("ignored")           # group never saved
assert not send("ext-on").get("ignored")            # managed group
s = SessionLocal()
assert [c.group_id for c in s.query(Conversation).all()] == ["on"]
assert s.query(Message).count() == 1
assert s.query(ActivityLog).filter(ActivityLog.event_type == "zalo.message_received").count() == 1
print("OK: inbound filter checks passed")
