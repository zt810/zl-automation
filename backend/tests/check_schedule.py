"""Run from the repo root: .venv/Scripts/python backend/tests/check_schedule.py
Check: one round per task in the queue, default reminders kept, interval >= queue time."""
import os, sys, tempfile
from datetime import datetime, timezone, timedelta
sys.stdout.reconfigure(encoding="utf-8")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db").replace("\\", "/")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient
from app.main import app, reminder_sweep, initialize_system_data
from app.database import Base, engine, SessionLocal
from app.models import Account, Group, Task, Outbox, Setting
from app.task_registry import load_plugins

load_plugins("")
Base.metadata.create_all(bind=engine)
db = SessionLocal(); initialize_system_data(db)
db.add(Account(id="acc", name="A", status="connected"))
db.flush()
from app.models import CAM
db.get(CAM, "fixed-kam-01").account_id = "acc"
for i in range(2):
    db.add(Group(id=f"g{i}", external_id=f"ext{i}", name=f"G{i}", account_id="acc", cam_id="fixed-kam-01"))
db.get(Setting, "auto_send_reminders").value = "true"
db.get(Setting, "min_send_interval_ms").value = "17000"
db.commit()
client = TestClient(app)  # no startup: no background loop, no gateway calls
now = datetime.now(timezone.utc)

def create(**kw):
    body = {"title": "T", "distribution_type": "specific", "group_ids": ["g0", "g1"],
            "deadline": (now + timedelta(hours=1)).isoformat(), **kw}
    return client.post("/api/tasks", json=body)

def outbox(task_id):
    s = SessionLocal(); rows = s.query(Outbox).filter(Outbox.task_id == task_id).order_by(Outbox.created_at).all(); s.close()
    return rows

def send_all(task_id):
    s = SessionLocal()
    for o in s.query(Outbox).filter(Outbox.task_id == task_id, Outbox.state.in_(["pending", "approved"])).all(): o.state = "sent"
    s.commit(); s.close()

def rewind(task_id, seconds):
    s = SessionLocal(); t = s.get(Task, task_id); d = dict(t.details)
    for k in ("send_at", "message_schedule_last_queued_at"):
        if d.get(k): d[k] = (datetime.fromisoformat(d[k]) - timedelta(seconds=seconds)).isoformat()
    t.details = d; s.commit(); s.close()

# 1. Interval shorter than one queue round (2 groups x 17s = 34s) is rejected.
r = create(message_count=3, message_interval_seconds=20)
assert r.status_code == 400 and "34" in r.json()["detail"], r.text
# 2. Schedule that fits only without queue time is rejected near the deadline.
r = create(message_count=2, message_interval_seconds=3600 - 10)
assert r.status_code == 400, r.text

# 3. One round at a time (deadline 2 days away, so no default reminder is due yet).
r = create(message_count=3, message_interval_seconds=60, deadline=(now + timedelta(hours=48)).isoformat())
assert r.status_code == 200, r.text
tid = r.json()["id"]
reminder_sweep()
assert [o.purpose for o in outbox(tid)] == ["task_initial"] * 2
rewind(tid, 600); reminder_sweep()
assert len(outbox(tid)) == 2, "repeat must wait while the first round is still queued"
send_all(tid); reminder_sweep()
assert [o.purpose for o in outbox(tid)][2:] == ["task_repeat_001"] * 2, [o.purpose for o in outbox(tid)]
send_all(tid); rewind(tid, 100); reminder_sweep()
assert [o.purpose for o in outbox(tid)][4:] == ["task_repeat_002"] * 2, [o.purpose for o in outbox(tid)]

def task_started(hours_ago, deadline_in):
    """A task whose first message went out hours_ago, with the deadline deadline_in from now."""
    tid = create(deadline=(now + timedelta(hours=48)).isoformat()).json()["id"]
    reminder_sweep(); send_all(tid)
    s = SessionLocal(); t = s.get(Task, tid); d = dict(t.details)
    d["send_at"] = (now - timedelta(hours=hours_ago)).isoformat(); t.details = d
    t.created_at = now - timedelta(hours=hours_ago); t.deadline = now + deadline_in
    s.commit(); s.close()
    reminder_sweep(); send_all(tid); reminder_sweep()
    s = SessionLocal(); details = dict(s.get(Task, tid).details); s.close()
    return [o.purpose for o in outbox(tid) if o.purpose.startswith("reminder")], details, tid

# 4a. Only the first milestone (24h) is due: one reminder.
reminders, _, _ = task_started(30, timedelta(hours=3))
assert reminders == ["reminder_due_first"] * 2, reminders
# 4b. Both milestones are due at once (e.g. the server was down): only the later one is sent.
reminders, details, tid = task_started(30, timedelta(hours=1))
assert reminders == ["reminder_due_second"] * 2 and details["reminder_first_skipped"] == "superseded", (reminders, details)
# Reminder text shows the deadline in local time (Asia/Ho_Chi_Minh, UTC+7) and the real time left.
from zoneinfo import ZoneInfo
local = (now + timedelta(hours=1)).astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%d/%m/%Y %H:%M")
reminder = next(o.content for o in outbox(tid) if o.purpose == "reminder_due_second")
assert local in reminder and ("còn khoảng 59 phút" in reminder or "còn khoảng 1 giờ" in reminder), reminder
# 4c. Task created 1 hour before its deadline: both milestones passed before the first
# message, so no reminder follows the request right away.
r = create(); tid = r.json()["id"]
reminder_sweep(); send_all(tid); reminder_sweep(); send_all(tid); reminder_sweep()
assert [o.purpose for o in outbox(tid)] == ["task_initial"] * 2, [o.purpose for o in outbox(tid)]

# 5. After the deadline, unsent pre-deadline messages are dropped so they cannot block the overdue reminder.
r = create(); tid = r.json()["id"]
reminder_sweep()  # initial: pending, never approved
s = SessionLocal(); t = s.get(Task, tid); t.deadline = now - timedelta(hours=23, minutes=30); s.commit(); s.close()
reminder_sweep()
states = {(o.purpose, o.state) for o in outbox(tid)}
assert ("task_initial", "cancelled") in states and any(p == "reminder_overdue" for p, _ in states), states
print("OK: all schedule checks passed")
