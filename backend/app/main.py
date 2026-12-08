from pathlib import Path
import uuid
import asyncio
import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text, DateTime, JSON, or_
from .config import settings
from .database import Base, engine, SessionLocal
from .models import Account, CAM, Group, Shop, Task, TaskIntake, Conversation, Message, Outbox, ActivityLog, Setting
from .routers.api import router
from .services.logging import log
from .task_registry import load_plugins, get_task_type

app = FastAPI(title=settings.app_name, version="0.1.0", description="Local-first Zalo operations control plane")
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
Path(settings.storage_dir).mkdir(parents=True, exist_ok=True)
app.mount("/storage", StaticFiles(directory=settings.storage_dir), name="storage")
reminder_task: asyncio.Task | None = None


FIXED_KAMS = [
    (f"fixed-kam-{i:02d}", f"KAM {i:02d}") for i in range(1, 7)
]


def remove_legacy_demo_data(db: Session):
    """Remove only records created by the former demo seeder; preserve operational data."""
    demo_account_ids = [row[0] for row in db.query(Account.id).filter(Account.id.like("demo-account-%")).all()]
    demo_cam_ids = [row[0] for row in db.query(CAM.id).filter(CAM.id.like("demo-cam-%")).all()]
    demo_group_ids = [row[0] for row in db.query(Group.id).filter(
        (Group.id.like("demo-group-%")) | (Group.external_id.like("DEMO-%"))
    ).all()]
    demo_task_ids = [row[0] for row in db.query(Task.id).filter(Task.id.like("demo-task-%")).all()]
    demo_shop_ids = [row[0] for row in db.query(Shop.id).filter(Shop.id.like("demo-shop-%")).all()]

    db.query(ActivityLog).filter(ActivityLog.event_type == "system.demo_seeded").delete(synchronize_session=False)

    db.query(Outbox).filter(
        (Outbox.thread_id.like("DEMO-%")) |
        (Outbox.task_id.in_(demo_task_ids) if demo_task_ids else False) |
        (Outbox.account_id.in_(demo_account_ids) if demo_account_ids else False)
    ).delete(synchronize_session=False)

    conversation_query = db.query(Conversation.id).filter(
        (Conversation.external_thread_id.like("DEMO-%")) |
        (Conversation.account_id.in_(demo_account_ids) if demo_account_ids else False) |
        (Conversation.group_id.in_(demo_group_ids) if demo_group_ids else False)
    )
    demo_conversation_ids = [row[0] for row in conversation_query.all()]
    if demo_conversation_ids:
        db.query(Message).filter(Message.conversation_id.in_(demo_conversation_ids)).delete(synchronize_session=False)
        db.query(Conversation).filter(Conversation.id.in_(demo_conversation_ids)).delete(synchronize_session=False)

    intake_query = db.query(TaskIntake).filter(
        (TaskIntake.account_id.in_(demo_account_ids) if demo_account_ids else False) |
        (TaskIntake.group_id.in_(demo_group_ids) if demo_group_ids else False) |
        (TaskIntake.created_task_id.in_(demo_task_ids) if demo_task_ids else False)
    )
    intake_query.delete(synchronize_session=False)

    if demo_group_ids:
        db.query(Task).filter(Task.group_id.in_(demo_group_ids)).update({Task.group_id: None}, synchronize_session=False)
        db.query(Shop).filter(Shop.group_id.in_(demo_group_ids)).update({Shop.group_id: None}, synchronize_session=False)
    if demo_shop_ids:
        db.query(Task).filter(Task.shop_id.in_(demo_shop_ids)).update({Task.shop_id: None}, synchronize_session=False)
    if demo_account_ids:
        db.query(Group).filter(Group.account_id.in_(demo_account_ids)).update({Group.account_id: None}, synchronize_session=False)
        db.query(Task).filter(Task.account_id.in_(demo_account_ids)).update({Task.account_id: None}, synchronize_session=False)
        db.query(CAM).filter(CAM.account_id.in_(demo_account_ids)).update({CAM.account_id: None}, synchronize_session=False)
    if demo_task_ids:
        db.query(Task).filter(Task.id.in_(demo_task_ids)).delete(synchronize_session=False)
    db.query(Shop).filter(Shop.id.like("demo-shop-%")).delete(synchronize_session=False)
    if demo_group_ids:
        db.query(Group).filter(Group.id.in_(demo_group_ids)).delete(synchronize_session=False)
    if demo_cam_ids:
        db.query(CAM).filter(CAM.id.in_(demo_cam_ids)).delete(synchronize_session=False)
    if demo_account_ids:
        db.query(Account).filter(Account.id.in_(demo_account_ids)).delete(synchronize_session=False)

    # Enforce exactly six fixed KAM slots. If an older manually-created KAM exists,
    # detach its operational records before removing the obsolete slot.
    fixed_ids = [item[0] for item in FIXED_KAMS]
    obsolete_ids = [row[0] for row in db.query(CAM.id).filter(~CAM.id.in_(fixed_ids)).all()]
    if obsolete_ids:
        db.query(Group).filter(Group.cam_id.in_(obsolete_ids)).update({Group.cam_id: None}, synchronize_session=False)
        db.query(Task).filter(Task.cam_id.in_(obsolete_ids)).update({Task.cam_id: None}, synchronize_session=False)
        db.query(Shop).filter(Shop.cam_id.in_(obsolete_ids)).update({Shop.cam_id: None}, synchronize_session=False)
        db.query(CAM).filter(CAM.id.in_(obsolete_ids)).delete(synchronize_session=False)


def initialize_system_data(db: Session):
    # Lightweight SQLite-compatible migrations for new optional metadata columns.
    inspector = inspect(engine)
    if "groups" in inspector.get_table_names() and "member_ids" not in {c["name"] for c in inspector.get_columns("groups")}:
        json_type = str(JSON().compile(dialect=engine.dialect))
        with engine.begin() as conn: conn.execute(text(f"ALTER TABLE groups ADD COLUMN member_ids {json_type}"))
    if "task_intakes" in inspector.get_table_names() and "suggested_deadline" not in {c["name"] for c in inspector.get_columns("task_intakes")}:
        datetime_type = str(DateTime(timezone=True).compile(dialect=engine.dialect))
        with engine.begin() as conn: conn.execute(text(f"ALTER TABLE task_intakes ADD COLUMN suggested_deadline {datetime_type}"))
    if "outbox" in inspector.get_table_names() and "purpose" not in {c["name"] for c in inspector.get_columns("outbox")}:
        string_type = "VARCHAR(40)"
        with engine.begin() as conn: conn.execute(text(f"ALTER TABLE outbox ADD COLUMN purpose {string_type} NOT NULL DEFAULT 'task'"))
    remove_legacy_demo_data(db)
    for kam_id, name in FIXED_KAMS:
        kam = db.get(CAM, kam_id)
        if kam is None:
            db.add(CAM(id=kam_id, name=name, account_id=None, max_groups=50, is_active=True, notes=""))
        else:
            kam.name = name
    defaults = {
        "auto_send_reminders": "true" if settings.auto_send_reminders else "false",
        "min_send_interval_ms": "12000",
        "reminder_first_hours_before": "24",
        "reminder_second_hours_before": "2",
        "overdue_reminder_hours_after": "23",
    }
    for key, value in defaults.items():
        if not db.get(Setting, key): db.add(Setting(key=key, value=value))

    # Remove the former built-in canned reply rules, but retain operator-authored rules.
    rules_setting = db.get(Setting, "auto_reply_rules")
    if rules_setting and rules_setting.value:
        try:
            stored_rules = json.loads(rules_setting.value)
            retired_rule_ids = {"confirm-fixed", "price-update", "banner-update", "deadline-status"}
            if isinstance(stored_rules, list):
                remaining_rules = [rule for rule in stored_rules if not isinstance(rule, dict) or rule.get("id") not in retired_rule_ids]
                rules_setting.value = json.dumps(remaining_rules, ensure_ascii=False)
        except (TypeError, json.JSONDecodeError):
            rules_setting.value = "[]"

    groups_setting = db.get(Setting, "auto_reply_group_ids")
    if groups_setting and groups_setting.value:
        try:
            selected_group_ids = json.loads(groups_setting.value)
            valid_group_ids = {row[0] for row in db.query(Group.id).filter(Group.is_active == True).all()}
            groups_setting.value = json.dumps(
                [group_id for group_id in selected_group_ids if isinstance(group_id, str) and group_id in valid_group_ids]
                if isinstance(selected_group_ids, list) else [],
                ensure_ascii=False,
            )
        except (TypeError, json.JSONDecodeError):
            groups_setting.value = "[]"

    enabled_setting = db.get(Setting, "auto_reply_enabled")
    if enabled_setting and enabled_setting.value == "true":
        try:
            configured_rules = json.loads(rules_setting.value) if rules_setting and rules_setting.value else []
        except (TypeError, json.JSONDecodeError):
            configured_rules = []
        try:
            configured_groups = json.loads(groups_setting.value) if groups_setting and groups_setting.value else []
        except (TypeError, json.JSONDecodeError):
            configured_groups = []
        if not configured_rules or not configured_groups:
            enabled_setting.value = "false"

    db.commit()


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they are stored in UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _local_deadline(deadline: datetime | None) -> str:
    if not deadline: return "—"
    return _as_utc(deadline).astimezone(ZoneInfo(settings.timezone)).strftime("%d/%m/%Y %H:%M")


def _time_left(deadline: datetime | None, now: datetime) -> str:
    """Real time remaining, e.g. "còn khoảng 2 giờ" or "còn khoảng 28 phút"."""
    if not deadline: return "sắp đến hạn"
    minutes = int((_as_utc(deadline) - now).total_seconds() // 60)
    if minutes <= 0: return "đã đến hạn"
    if minutes < 60: return f"còn khoảng {minutes} phút"
    hours = round(minutes / 60)
    return f"còn khoảng {hours} giờ" if hours < 48 else f"còn khoảng {round(hours / 24)} ngày"


def _queue_task_message(db: Session, task: Task, now: datetime, *, reminder_key: str | None = None, auto_send: bool = False, schedule_index: int | None = None):
    details = dict(task.details or {})
    group_ids = details.get("group_ids") or ([task.group_id] if task.group_id else [])
    group_ids = list(dict.fromkeys(str(x) for x in group_ids if x))
    if not group_ids: return 0
    shop = db.get(Shop, task.shop_id) if task.shop_id else None
    context = dict(details); context.update({"task_title": task.title, "shop_name": shop.name if shop else "shop"})
    deadline_text = _local_deadline(task.deadline)
    if reminder_key == "overdue":
        content = f"Chào shop, nhiệm vụ '{task.title}' đã quá hạn. Hạn xử lý: {deadline_text}. Shop vui lòng cập nhật tiến độ sớm giúp mình nhé."
    elif reminder_key == "repeat":
        content = f"Chào shop, bên mình nhắc lại nhiệm vụ: {task.title}. Hạn xử lý: {deadline_text}. Shop vui lòng cập nhật tiến độ giúp mình nhé."
    elif reminder_key:
        content = f"Chào shop, bên mình nhắc lại nhiệm vụ: {task.title}. Nhiệm vụ {_time_left(task.deadline, now)} (hạn: {deadline_text}). Shop vui lòng cập nhật tiến độ giúp mình nhé."
    else:
        definition = get_task_type(task.task_type)
        content = definition.build_shop_message(context) if definition.build_shop_message else f"Chào shop, bên mình cần hỗ trợ xử lý nhiệm vụ: {task.title}. {task.description}".strip()
    created = 0
    for group_id in group_ids:
        group = db.get(Group, group_id)
        account = db.get(Account, group.account_id) if group and group.account_id else None
        kam = db.get(CAM, group.cam_id) if group and group.cam_id else None
        if not group or not group.is_active or group.is_lead_source or not group.external_id or group.external_id.startswith("DEMO-") or not account or account.status != "connected" or not kam or not kam.is_active:
            continue
        purpose = (
            "task_initial" if schedule_index == 0
            else f"task_repeat_{schedule_index:03d}" if schedule_index is not None
            else f"reminder_{reminder_key}" if reminder_key
            else "task_initial"
        )
        duplicate_query = db.query(Outbox).filter(
            Outbox.task_id == task.id,
            Outbox.account_id == account.id,
            Outbox.thread_id == group.external_id,
            Outbox.purpose == purpose,
        )
        if duplicate_query.filter(Outbox.state.in_(["pending", "approved", "processing", "sent", "unknown"])).first(): continue
        db.add(Outbox(id=str(uuid.uuid4()), request_id=str(uuid.uuid4()), account_id=account.id, thread_id=group.external_id,
            thread_type="group", content=content, task_id=task.id, purpose=purpose, state="approved" if auto_send else "pending"))
        created += 1
    if created and not reminder_key and task.status == "new": task.status = "queued"
    return created


def reminder_sweep():
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(minutes=5)
        for stale in db.query(Outbox).filter(Outbox.state == "processing", Outbox.created_at < stale_cutoff).all():
            stale.state = "unknown"; stale.last_error = "Gateway stopped or timed out while processing. Inspect the Zalo conversation before creating a replacement message."; stale.processed_at = now
            log(db, "outbox.stale_unknown", f"Outbox {stale.id} chuyển UNKNOWN do xử lý bị gián đoạn.", "warning", "outbox", stale.id)
        auto_row = db.get(Setting, "auto_send_reminders")
        auto_send = auto_row.value == "true" if auto_row else settings.auto_send_reminders
        first_h = int((db.get(Setting, "reminder_first_hours_before").value if db.get(Setting, "reminder_first_hours_before") else "24") or "24")
        second_h = int((db.get(Setting, "reminder_second_hours_before").value if db.get(Setting, "reminder_second_hours_before") else "2") or "2")
        overdue_h = int((db.get(Setting, "overdue_reminder_hours_after").value if db.get(Setting, "overdue_reminder_hours_after") else "23") or "23")
        tasks = db.query(Task).filter(Task.status.notin_(["completed", "cancelled", "failed"])).all()
        for task in tasks:
            details = dict(task.details or {})
            deadline = task.deadline
            if deadline and deadline.tzinfo is None: deadline = deadline.replace(tzinfo=timezone.utc)
            if task.status in {"completed", "cancelled", "failed"}:
                db.query(Outbox).filter(Outbox.task_id == task.id, Outbox.state.in_(["pending", "approved", "failed"])).update(
                    {Outbox.state: "cancelled", Outbox.last_error: "Nhiệm vụ đã kết thúc; tin nhắn chưa gửi đã bị hủy."}, synchronize_session=False)
                continue
            if deadline and now >= deadline + timedelta(hours=24):
                previous = task.status; task.status = "cancelled"
                cancelled = db.query(Outbox).filter(Outbox.task_id == task.id, Outbox.state.in_(["pending", "approved", "failed"])).update(
                    {Outbox.state: "cancelled", Outbox.last_error: "Nhiệm vụ tự động hủy sau 24 giờ kể từ deadline."}, synchronize_session=False)
                log(db, "task.auto_cancelled", f"Nhiệm vụ '{task.title}' tự động hủy sau 24 giờ quá deadline. Đã hủy {cancelled} tin chưa gửi.", "warning", "task", task.id)
                continue
            unsent = db.query(Outbox).filter(Outbox.task_id == task.id, Outbox.state.in_(["pending", "approved", "processing"]))
            if deadline and now >= deadline:
                # Pre-deadline messages expire at the deadline; drop unsent ones here too
                # (the claim only sees approved items), so they cannot block the overdue reminder.
                unsent.filter(Outbox.state.in_(["pending", "approved"]), or_(
                    Outbox.purpose.in_(["task_initial", "reminder_due_first", "reminder_due_second"]),
                    Outbox.purpose.like("task_repeat_%"),
                )).update({Outbox.state: "cancelled", Outbox.last_error: "Tin nhắn trước hạn đã hết hiệu lực sau deadline."}, synchronize_session=False)
            # One round at a time: a task's next message (repeat or reminder) waits until every
            # message of its previous round has left the queue. The queue sends one message per
            # min_send_interval across all groups, so a short task interval would otherwise stack
            # rounds on top of each other in the same groups.
            in_flight = unsent.first() is not None
            # Per-task message schedule: total count includes the first request.
            # Each occurrence enters Outbox only when its own due time arrives.
            if "message_count" in details:
                send_at_raw = details.get("send_at")
                try: send_at = datetime.fromisoformat(send_at_raw) if send_at_raw else task.created_at
                except (TypeError, ValueError): send_at = task.created_at
                if send_at.tzinfo is None: send_at = send_at.replace(tzinfo=timezone.utc)
                message_count = max(1, min(10000, int(details.get("message_count") or 1)))
                interval_seconds = max(5, min(2592000, int(details.get("message_interval_seconds") or 86400)))
                next_index = max(0, int(details.get("message_schedule_next_index") or 0))
                while next_index < message_count:
                    due_at = send_at + timedelta(seconds=next_index * interval_seconds)
                    last_queued_raw = details.get("message_schedule_last_queued_at")
                    try:
                        last_queued_at = datetime.fromisoformat(last_queued_raw) if last_queued_raw else None
                    except (TypeError, ValueError):
                        last_queued_at = None
                    if last_queued_at and last_queued_at.tzinfo is None:
                        last_queued_at = last_queued_at.replace(tzinfo=timezone.utc)
                    if last_queued_at:
                        due_at = max(due_at, last_queued_at + timedelta(seconds=interval_seconds))
                    if deadline and due_at > deadline:
                        details["message_schedule_next_index"] = message_count
                        details["message_schedule_finished"] = True
                        break
                    if now < due_at or (next_index > 0 and in_flight):
                        break
                    reminder_key = None if next_index == 0 else "repeat"
                    created = _queue_task_message(
                        db, task, now, reminder_key=reminder_key,
                        auto_send=(auto_send if next_index > 0 else False),
                        schedule_index=next_index
                    )
                    in_flight = in_flight or created > 0
                    details["message_schedule_last_queued_at"] = now.isoformat()
                    details["message_schedule_next_index"] = next_index + 1
                    details[f"message_{next_index + 1}_queued_at"] = now.isoformat()
                    details[f"message_{next_index + 1}_outbox_count"] = created
                    if next_index == 0:
                        details["initial_message_queued"] = True
                        details["initial_message_queued_at"] = now.isoformat()
                    log(
                        db, "task.scheduled_message_queued",
                        f"Đã đưa tin {next_index + 1}/{message_count} của '{task.title}' vào hàng duyệt ({created} nhóm).",
                        entity_type="task", entity_id=task.id
                    )
                    next_index += 1
                task.details = details
            else:
                # Backward compatibility for tasks created before per-task schedules.
                if not details.get("initial_message_queued"):
                    send_at_raw = details.get("send_at")
                    try: send_at = datetime.fromisoformat(send_at_raw) if send_at_raw else task.created_at
                    except (TypeError, ValueError): send_at = task.created_at
                    if send_at.tzinfo is None: send_at = send_at.replace(tzinfo=timezone.utc)
                    if now >= send_at and (deadline is None or now <= deadline):
                        created = _queue_task_message(db, task, now, auto_send=False)
                        if created:
                            details["initial_message_queued"] = True
                            details["initial_message_queued_at"] = now.isoformat()
                            details["initial_message_count"] = created
                            task.details = details
                            log(db, "task.initial_message_queued", f"Đã đưa {created} tin yêu cầu của '{task.title}' vào hàng chờ duyệt.", entity_type="task", entity_id=task.id)
            if deadline is None:
                task.details = details
                continue
            # Default reminders (2 before the deadline, 1 after) apply to every task; the custom
            # message_count schedule adds to them. They share the one-round-at-a-time rule.
            try: start = _as_utc(datetime.fromisoformat(details["send_at"]))
            except (KeyError, TypeError, ValueError): start = _as_utc(task.created_at)
            milestones = [(marker, deadline - timedelta(hours=hours)) for marker, hours in (("first", first_h), ("second", second_h))]
            for marker, due_at in milestones:
                key = f"reminder_{marker}_queued"
                hours = first_h if marker == "first" else second_h
                if details.get(key): continue
                # A milestone that had already passed when the first message went out is skipped:
                # reminding right after the request itself is just a duplicate.
                # A milestone overtaken by a later one that is also due is skipped too, so the shop
                # gets one reminder ("còn khoảng 2 giờ") instead of two in a row.
                skip = ("before_first_message" if due_at <= start
                        else "superseded" if any(later > due_at and now >= later for _, later in milestones) else "")
                if skip:
                    details[key] = True; details[f"reminder_{marker}_skipped"] = skip
                    continue
                if now >= due_at and now < deadline and not in_flight:
                    created = _queue_task_message(db, task, now, reminder_key=f"due_{marker}", auto_send=auto_send)
                    in_flight = in_flight or created > 0
                    details[key] = True; details[f"reminder_{marker}_queued_at"] = now.isoformat()
                    details["message_schedule_last_queued_at"] = now.isoformat()  # next repeat waits a full interval
                    log(db, f"reminder.due_{marker}", f"Đã tạo {created} tin nhắc trước hạn ({hours} giờ) cho '{task.title}'.", entity_type="task", entity_id=task.id)
            if now >= deadline and task.status != "overdue": task.status = "overdue"
            overdue_key = "overdue_reminder_queued"
            overdue_at = deadline + timedelta(hours=overdue_h)
            if now >= overdue_at and now < deadline + timedelta(hours=24) and not details.get(overdue_key) and not in_flight:
                created = _queue_task_message(db, task, now, reminder_key="overdue", auto_send=auto_send)
                details[overdue_key] = True; details["overdue_reminder_queued_at"] = now.isoformat()
                log(db, "reminder.overdue", f"Đã tạo {created} tin nhắc quá hạn cho '{task.title}'.", entity_type="task", entity_id=task.id)
            task.details = details
        db.commit()
    except Exception:
        db.rollback(); raise
    finally:
        db.close()

async def reminder_loop():
    while True:
        await asyncio.sleep(1)
        await asyncio.to_thread(reminder_sweep)

@app.on_event("startup")
async def on_startup():
    global reminder_task
    load_plugins(settings.task_plugin_modules)
    Base.metadata.create_all(bind=engine)
    # Lightweight forward-compatible migration for existing local databases.
    # SQLite and PostgreSQL both accept a JSON column added this way.
    try:
        outbox_columns = {column["name"] for column in inspect(engine).get_columns("outbox")}
        if "mentions" not in outbox_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE outbox ADD COLUMN mentions JSON"))
        shop_columns = {column["name"] for column in inspect(engine).get_columns("shops")}
        if "owner_zalo_url" not in shop_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE shops ADD COLUMN owner_zalo_url TEXT NOT NULL DEFAULT ''"))
        account_columns = {column["name"] for column in inspect(engine).get_columns("accounts")}
        if "zalo_display_name" not in account_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE accounts ADD COLUMN zalo_display_name VARCHAR(180) NOT NULL DEFAULT ''"))
    except Exception as migration_error:
        # Startup should fail loudly rather than silently losing mention metadata.
        raise RuntimeError(f"Database migration failed: {migration_error}") from migration_error
    db = SessionLocal()
    try: initialize_system_data(db)
    finally: db.close()
    reminder_task = asyncio.create_task(reminder_loop())

@app.on_event("shutdown")
async def on_shutdown():
    global reminder_task
    if reminder_task:
        reminder_task.cancel()
        try: await reminder_task
        except asyncio.CancelledError: pass
