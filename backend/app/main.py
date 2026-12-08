from pathlib import Path
import uuid
import asyncio
import json
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from sqlalchemy import inspect, text
from .config import settings
from .database import Base, engine, SessionLocal
from .models import Account, CAM, Group, Shop, Task, TaskIntake, Conversation, Message, Outbox, ActivityLog, Setting
from .routers.api import router
from .services.logging import log
from .task_registry import load_plugins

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
    remove_legacy_demo_data(db)
    for kam_id, name in FIXED_KAMS:
        kam = db.get(CAM, kam_id)
        if kam is None:
            db.add(CAM(id=kam_id, name=name, account_id=None, max_groups=50, is_active=True, notes=""))
        else:
            kam.name = name
    if not db.get(Setting, "auto_send_reminders"):
        db.add(Setting(key="auto_send_reminders", value="true" if settings.auto_send_reminders else "false"))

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


def reminder_sweep():
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(minutes=5)
        stale_items = db.query(Outbox).filter(
            Outbox.state == "processing", Outbox.created_at < stale_cutoff
        ).all()
        for stale in stale_items:
            stale.state = "unknown"
            stale.last_error = "Gateway stopped or timed out while processing. Inspect the Zalo conversation before creating a replacement message."
            stale.processed_at = now
            log(db, "outbox.stale_unknown", f"Outbox {stale.id} chuyển UNKNOWN do xử lý bị gián đoạn.", "warning", "outbox", stale.id)

        tasks = db.query(Task).filter(
            Task.deadline.is_not(None),
            Task.status.notin_(["completed", "cancelled", "failed"])
        ).all()
        auto_row = db.get(Setting, "auto_send_reminders")
        auto_send = auto_row.value == "true" if auto_row else settings.auto_send_reminders

        for task in tasks:
            deadline = task.deadline
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)

            # Hard stop: 24 hours after deadline, cancel the task and every
            # queued message that has not entered processing.
            if now >= deadline + timedelta(hours=24):
                old_status = task.status
                task.status = "cancelled"
                cancelled_count = db.query(Outbox).filter(
                    Outbox.task_id == task.id,
                    Outbox.state.in_(["pending", "approved", "failed"])
                ).update(
                    {
                        Outbox.state: "cancelled",
                        Outbox.last_error: "Nhiệm vụ tự động hủy sau 24 giờ kể từ deadline; tin nhắn chưa gửi đã bị hủy."
                    },
                    synchronize_session=False
                )
                log(
                    db, "task.auto_cancelled",
                    f"Nhiệm vụ '{task.title}' tự động hủy sau 24 giờ quá deadline (trạng thái trước đó: {old_status}). Đã hủy {cancelled_count} tin nhắn chưa gửi.",
                    "warning", "task", task.id
                )
                continue

            reminder_type = None
            if deadline < now:
                if task.status != "overdue":
                    task.status = "overdue"
                reminder_type = "reminder.overdue"
            elif deadline - now <= timedelta(hours=settings.reminder_hours_before):
                reminder_type = "reminder.due_soon"

            if not reminder_type:
                continue

            details = task.details or {}
            group_ids = details.get("group_ids", []) if isinstance(details, dict) else []
            if not isinstance(group_ids, list) or not group_ids:
                group_ids = [task.group_id] if task.group_id else []
            group_ids = list(dict.fromkeys(str(value) for value in group_ids if value))
            if not group_ids:
                continue

            label = "đã quá hạn" if reminder_type.endswith("overdue") else "sắp đến hạn"
            content = (
                f"Chào shop, bên mình nhắc lại nhiệm vụ: {task.title}. "
                f"Nhiệm vụ {label} (hạn: {deadline.astimezone().strftime('%d/%m/%Y %H:%M')}). "
                "Shop vui lòng cập nhật tiến độ giúp mình nhé."
            )
            created_count = 0
            for group_id in group_ids:
                group = db.get(Group, group_id)
                account = db.get(Account, group.account_id) if group and group.account_id else None
                cam = db.get(CAM, group.cam_id) if group and group.cam_id else None
                if (
                    not group or not group.is_active or not group.external_id
                    or group.external_id.startswith("DEMO-")
                    or not account or account.status != "connected"
                    or not cam or not cam.is_active
                ):
                    continue

                recent_outbox = db.query(Outbox).filter(
                    Outbox.task_id == task.id,
                    Outbox.account_id == account.id,
                    Outbox.thread_id == group.external_id,
                    Outbox.created_at >= now - timedelta(hours=20)
                ).first()
                if recent_outbox:
                    continue

                safe_auto_send = bool(auto_send and group.account_id == account.id)
                item = Outbox(
                    id=str(uuid.uuid4()), request_id=str(uuid.uuid4()),
                    account_id=account.id, thread_id=group.external_id,
                    thread_type="group", content=content, task_id=task.id,
                    state="approved" if safe_auto_send else "pending"
                )
                db.add(item)
                created_count += 1

            if created_count:
                note = "tự động duyệt" if auto_send else "chờ duyệt"
                log(
                    db, reminder_type,
                    f"Đã tạo {created_count} tin nhắc cho task '{task.title}' ({note}).",
                    entity_type="task", entity_id=task.id
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

async def reminder_loop():
    while True:
        await asyncio.sleep(60)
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
