from __future__ import annotations
import uuid, shutil, json, re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Header, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from sqlalchemy import desc, func
import httpx
from ..database import get_db
from ..models import Account, CAM, Group, Shop, Task, TaskIntake, Conversation, Message, Outbox, ActivityLog, Setting
from ..schemas import AccountCreate, CamPatch, ShopCreate, TaskCreate, TaskPatch, LeadIntakeConvert, OutboxCreate, InboundEvent, GatewayAccountStatus, GatewayResult, GoogleSyncRequest, S2SCreate
from ..config import settings
from ..task_registry import list_task_types, get_task_type
from ..services.logging import log
from ..services.auto_reply import select_reply_rule
from ..services.ai_reply import ai_enabled, ai_answer, ESCALATE, SKIP
import anthropic
from ..services.auto_reply_importer import (
    MAX_IMPORT_FILE_BYTES,
    RuleImportError,
    parse_auto_reply_rules_file,
)
from ..services.lead_intake import classify_lead_message
from starlette.concurrency import run_in_threadpool
from ..services.s2s import S2SError, find_uncompetitive, google_csv_url, mark_competitive, read_sheet, read_table, sheet_ref
from zoneinfo import ZoneInfo
from ..services.google_services import service_account_email, sync_sheet_rows, update_sheet_status, upload_drive_file

router = APIRouter(prefix="/api")

TERMINAL_TASK_STATES = {"completed", "cancelled", "failed"}
ALLOWED_TASK_STATES = {"new", "queued", "in_progress", "waiting_shop", "needs_check", "needs_review", "completed", "failed", "overdue", "cancelled"}

def _account(a: Account):
    return {"id": a.id, "name": a.name, "label": a.label, "status": a.status, "zca_user_id": a.zca_user_id,
            "zalo_display_name": a.zalo_display_name,
            "last_connected_at": a.last_connected_at, "last_error": a.last_error}

def _cam(c: CAM, db: Session):
    account = db.get(Account, c.account_id) if c.account_id else None
    group_count = db.query(Group).filter(Group.cam_id == c.id, Group.is_active == True).count()
    task_count = db.query(Task).filter(Task.cam_id == c.id, Task.status.notin_(list(TERMINAL_TASK_STATES))).count()
    return {"id": c.id, "name": c.name, "account_id": c.account_id, "account_name": account.name if account else "Chưa gán",
            "max_groups": c.max_groups, "group_count": group_count, "task_count": task_count, "is_active": c.is_active, "notes": c.notes}

def _task(t: Task, db: Session):
    shop = db.get(Shop, t.shop_id) if t.shop_id else None
    cam = db.get(CAM, t.cam_id) if t.cam_id else None
    group = db.get(Group, t.group_id) if t.group_id else None
    account = db.get(Account, t.account_id) if t.account_id else None
    details = t.details or {}
    target_group_ids = details.get("group_ids", []) if isinstance(details, dict) else []
    target_groups = []
    if isinstance(target_group_ids, list):
        for group_id in target_group_ids:
            target = db.get(Group, group_id) if isinstance(group_id, str) else None
            if target:
                target_cam = db.get(CAM, target.cam_id) if target.cam_id else None
                target_account = db.get(Account, target.account_id) if target.account_id else None
                target_groups.append({
                    "id": target.id, "name": target.name,
                    "cam_name": target_cam.name if target_cam else "Chưa gán KAM",
                    "account_name": target_account.name if target_account else "Chưa gán tài khoản",
                })
    return {"id": t.id, "title": t.title, "task_type": t.task_type, "description": t.description,
            "shop_id": t.shop_id, "shop_name": shop.name if shop else "—", "shop_url": shop.shop_url if shop else "",
            "group_id": t.group_id, "group_name": group.name if group else "Chưa gán nhóm",
            "external_group_id": group.external_id if group else "", "cam_id": t.cam_id, "cam_name": cam.name if cam else "Chưa gán CAM",
            "account_id": t.account_id, "account_name": account.name if account else "Chưa gán tài khoản",
            "status": t.status, "priority": t.priority, "deadline": t.deadline,
            "source_sheet_id": t.source_sheet_id, "source_sheet_row": t.source_sheet_row, "source_sheet_tab": t.source_sheet_tab,
            "drive_folder_id": t.drive_folder_id, "evidence_path": t.evidence_path, "evidence_drive_url": t.evidence_drive_url,
            "details": details, "target_groups": target_groups, "created_at": t.created_at, "updated_at": t.updated_at}

def _conversation(c: Conversation, db: Session):
    group = db.get(Group, c.group_id) if c.group_id else None
    account = db.get(Account, c.account_id)
    return {"id": c.id, "account_id": c.account_id, "account_name": account.name if account else "Zalo",
            "group_id": c.group_id, "external_thread_id": c.external_thread_id, "thread_type": c.thread_type,
            "title": group.name if group else c.title, "last_message": c.last_message,
            "last_message_at": c.last_message_at, "unread_count": c.unread_count, "status": c.status}

def _require_gateway(secret: str | None):
    if not secret or secret != settings.gateway_secret:
        raise HTTPException(401, "Gateway authentication failed")


def _remove_group_records(db: Session, group_ids: list[str]):
    if not group_ids:
        return
    groups = db.query(Group).filter(Group.id.in_(group_ids)).all()
    external_ids = [group.external_id for group in groups]
    conversation_ids = [row[0] for row in db.query(Conversation.id).filter(
        (Conversation.group_id.in_(group_ids)) | (Conversation.external_thread_id.in_(external_ids))
    ).all()]
    if conversation_ids:
        db.query(Message).filter(Message.conversation_id.in_(conversation_ids)).delete(synchronize_session=False)
        db.query(Conversation).filter(Conversation.id.in_(conversation_ids)).delete(synchronize_session=False)
    db.query(Outbox).filter(Outbox.thread_id.in_(external_ids)).delete(synchronize_session=False)
    db.query(TaskIntake).filter(TaskIntake.group_id.in_(group_ids)).update({TaskIntake.group_id: None}, synchronize_session=False)
    db.query(Task).filter(Task.group_id.in_(group_ids)).update({Task.group_id: None}, synchronize_session=False)
    db.query(Shop).filter(Shop.group_id.in_(group_ids)).update({Shop.group_id: None}, synchronize_session=False)
    db.query(ActivityLog).filter(ActivityLog.entity_id.in_(group_ids)).delete(synchronize_session=False)
    db.query(Group).filter(Group.id.in_(group_ids)).delete(synchronize_session=False)
    setting = db.get(Setting, "auto_reply_group_ids")
    if setting and setting.value:
        try:
            selected = json.loads(setting.value)
            setting.value = json.dumps([value for value in selected if value not in group_ids], ensure_ascii=False) if isinstance(selected, list) else "[]"
        except (TypeError, json.JSONDecodeError):
            setting.value = "[]"
        if not json.loads(setting.value or "[]"):
            enabled = db.get(Setting, "auto_reply_enabled")
            if enabled:
                enabled.value = "false"


def _remove_account_records(db: Session, account: Account):
    account_id = account.id
    account_name = account.name
    group_rows = db.query(Group.id, Group.external_id).filter(Group.account_id == account_id).all()
    group_ids = [row[0] for row in group_rows]
    external_ids = [row[1] for row in group_rows]
    conversation_query = db.query(Conversation.id).filter(Conversation.account_id == account_id)
    if group_ids:
        conversation_query = conversation_query.union(
            db.query(Conversation.id).filter(Conversation.group_id.in_(group_ids))
        )
    conversation_ids = [row[0] for row in conversation_query.all()]
    intake_ids = [row[0] for row in db.query(TaskIntake.id).filter(TaskIntake.account_id == account_id).all()]
    outbox_query = db.query(Outbox).filter(Outbox.account_id == account_id)
    if external_ids:
        outbox_query = db.query(Outbox).filter(
            (Outbox.account_id == account_id) | (Outbox.thread_id.in_(external_ids))
        )
    outbox_ids = [row[0] for row in outbox_query.with_entities(Outbox.id).all()]
    if conversation_ids:
        db.query(Message).filter(Message.conversation_id.in_(conversation_ids)).delete(synchronize_session=False)
        db.query(Conversation).filter(Conversation.id.in_(conversation_ids)).delete(synchronize_session=False)
    db.query(Message).filter(Message.account_id == account_id).delete(synchronize_session=False)
    outbox_query.delete(synchronize_session=False)
    db.query(TaskIntake).filter(TaskIntake.account_id == account_id).delete(synchronize_session=False)
    if group_ids:
        db.query(Task).filter(Task.group_id.in_(group_ids)).update({Task.group_id: None}, synchronize_session=False)
        db.query(Shop).filter(Shop.group_id.in_(group_ids)).update({Shop.group_id: None}, synchronize_session=False)
        db.query(TaskIntake).filter(TaskIntake.group_id.in_(group_ids)).update({TaskIntake.group_id: None}, synchronize_session=False)
        db.query(Group).filter(Group.id.in_(group_ids)).delete(synchronize_session=False)
    db.query(Task).filter(Task.account_id == account_id).update({Task.account_id: None}, synchronize_session=False)
    db.query(CAM).filter(CAM.account_id == account_id).update({CAM.account_id: None}, synchronize_session=False)
    related_ids = [account_id, *group_ids, *conversation_ids, *intake_ids, *outbox_ids]
    db.query(ActivityLog).filter(
        (ActivityLog.entity_id.in_(related_ids)) |
        ((ActivityLog.event_type == "zalo.groups_synced") & ActivityLog.message.like(f"Đồng bộ nhóm {account_name}:%"))
    ).delete(synchronize_session=False)
    setting = db.get(Setting, "auto_reply_group_ids")
    if setting and setting.value:
        try:
            selected = json.loads(setting.value)
            setting.value = json.dumps([value for value in selected if value not in group_ids], ensure_ascii=False) if isinstance(selected, list) else "[]"
        except (TypeError, json.JSONDecodeError):
            setting.value = "[]"
        if not json.loads(setting.value or "[]"):
            enabled = db.get(Setting, "auto_reply_enabled")
            if enabled:
                enabled.value = "false"
    db.delete(account)

@router.get("/health")
def health():
    return {"status": "ok", "service": settings.app_name, "time": datetime.now(timezone.utc)}

@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    task_counts = {status: db.query(Task).filter(Task.status == status).count() for status in ALLOWED_TASK_STATES}
    recent = db.query(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(8).all()
    accounts = db.query(Account).all()
    return {"tasks_total": db.query(Task).count(), "tasks_open": db.query(Task).filter(Task.status.notin_(list(TERMINAL_TASK_STATES))).count(),
            "tasks_overdue": task_counts.get("overdue", 0), "tasks_waiting": task_counts.get("waiting_shop", 0),
            "tasks_completed": task_counts.get("completed", 0), "shops_total": db.query(Shop).count(),
            "groups_total": db.query(Group).filter(Group.is_active == True).count(),
            "accounts_connected": sum(1 for a in accounts if a.status == "connected"), "accounts_total": len(accounts),
            "outbox_pending": db.query(Outbox).filter(Outbox.state.in_(["pending", "approved", "unknown"])).count(),
            "task_counts": task_counts,
            "recent_activity": [{"id": x.id, "level": x.level, "event_type": x.event_type, "message": x.message, "created_at": x.created_at} for x in recent]}

@router.get("/task-types")
def task_types():
    return list_task_types()

@router.get("/accounts")
def list_accounts(db: Session = Depends(get_db)):
    return [_account(x) for x in db.query(Account).order_by(Account.created_at).all()]

@router.post("/accounts")
def create_account(payload: AccountCreate, db: Session = Depends(get_db)):
    if db.query(Account).count() >= 6:
        raise HTTPException(409, "Chỉ được thêm tối đa 6 tài khoản")
    item = Account(id=str(uuid.uuid4()), name=payload.name, label=payload.label, status="disconnected")
    db.add(item); log(db, "account.created", f"Đã tạo cấu hình tài khoản {item.name}.", entity_type="account", entity_id=item.id); db.commit()
    return _account(item)

@router.post("/accounts/{account_id}/login")
async def login_account(account_id: str, db: Session = Depends(get_db)):
    item = db.get(Account, account_id)
    if not item: raise HTTPException(404, "Không tìm thấy tài khoản")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            res = await client.post(f"{settings.gateway_base_url}/accounts/{account_id}/login", headers={"X-Gateway-Key": settings.gateway_secret})
            res.raise_for_status()
            data = res.json()
    except Exception as exc:
        raise HTTPException(503, f"Không kết nối được Zalo Gateway: {exc}")
    item.status = "connecting"; item.last_error = ""; db.commit()
    return {"message": "Đã khởi tạo đăng nhập QR. Mở QR trong màn hình tài khoản và quét bằng Zalo.", **data}

@router.get("/accounts/{account_id}/qr/status")
async def account_qr_status(account_id: str):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.get(
                f"{settings.gateway_base_url}/accounts/{account_id}/qr/status",
                headers={"X-Gateway-Key": settings.gateway_secret},
            )
            res.raise_for_status()
            return res.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(exc.response.status_code, "Không lấy được trạng thái QR từ gateway")
    except httpx.RequestError:
        raise HTTPException(503, "Không kết nối được gateway")


@router.get("/accounts/{account_id}/qr")
async def account_qr(account_id: str):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get(
                f"{settings.gateway_base_url}/accounts/{account_id}/qr",
                headers={"X-Gateway-Key": settings.gateway_secret},
            )
            if res.status_code != 200:
                raise HTTPException(res.status_code, "QR chưa sẵn sàng")
            return Response(
                content=res.content,
                media_type=res.headers.get("content-type", "image/png"),
                headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
            )
    except httpx.RequestError:
        raise HTTPException(503, "Không kết nối được gateway")

async def _disconnect_gateway_account(account_id: str):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            await client.post(f"{settings.gateway_base_url}/accounts/{account_id}/disconnect", headers={"X-Gateway-Key": settings.gateway_secret})
    except Exception:
        # Local database cleanup must still complete if the gateway is offline.
        pass


@router.post("/accounts/{account_id}/disconnect")
async def disconnect_account(account_id: str, db: Session = Depends(get_db)):
    item = db.get(Account, account_id)
    if not item:
        raise HTTPException(404, "Không tìm thấy tài khoản")
    await _disconnect_gateway_account(account_id)
    _remove_account_records(db, item)
    db.commit()
    return {"ok": True, "deleted": True}


@router.post("/accounts/disconnect-all")
async def disconnect_all_accounts(db: Session = Depends(get_db)):
    items = db.query(Account).all()
    for item in items:
        await _disconnect_gateway_account(item.id)
        _remove_account_records(db, item)
    db.commit()
    return {"ok": True, "deleted": len(items)}

@router.get("/cams")
def list_cams(db: Session = Depends(get_db)):
    return [_cam(x, db) for x in db.query(CAM).order_by(CAM.name).all()]

@router.post("/cams")
def create_cam():
    raise HTTPException(405, "Danh sách KAM được cố định ở 6 vị trí; không thể tạo KAM mới.")

@router.patch("/cams/{cam_id}")
def patch_cam(cam_id: str, payload: CamPatch, db: Session = Depends(get_db)):
    item = db.get(CAM, cam_id)
    if not item:
        raise HTTPException(404, "Không tìm thấy KAM")
    changes = payload.model_dump(exclude_unset=True)
    if "account_id" in changes:
        account_id = changes["account_id"] or None
        if account_id and not db.get(Account, account_id):
            raise HTTPException(400, "Tài khoản Zalo không tồn tại")
        if account_id:
            occupied = db.query(CAM).filter(CAM.account_id == account_id, CAM.id != cam_id).first()
            if occupied:
                raise HTTPException(409, f"Tài khoản này đã được gán cho {occupied.name}")
            conflicting_group = db.query(Group).filter(
                Group.cam_id == cam_id, Group.account_id.is_not(None), Group.account_id != account_id
            ).first()
            if conflicting_group:
                raise HTTPException(409, "KAM đang được gán nhóm từ tài khoản Zalo khác. Hãy chuyển/gỡ ánh xạ nhóm trước khi đổi tài khoản.")
        item.account_id = account_id
    if changes.get("max_groups") is not None:
        item.max_groups = changes["max_groups"]
    log(db, "kam.updated", f"Đã cập nhật cấu hình {item.name}.", entity_type="cam", entity_id=item.id)
    db.commit()
    return _cam(item, db)

@router.get("/groups")
def list_groups(db: Session = Depends(get_db)):
    rows = db.query(Group).order_by(Group.name).all()
    return [{"id": x.id, "external_id": x.external_id, "name": x.name, "account_id": x.account_id, "cam_id": x.cam_id, "is_active": x.is_active,
             "is_lead_source": x.is_lead_source, "member_count": len(x.member_ids or []),
             "account_name": db.get(Account, x.account_id).name if x.account_id and db.get(Account, x.account_id) else "—",
             "cam_name": db.get(CAM, x.cam_id).name if x.cam_id and db.get(CAM, x.cam_id) else "Chưa gán"} for x in rows]

@router.post("/groups")
def create_group():
    raise HTTPException(405, "Không hỗ trợ tạo nhóm thủ công. Hãy đồng bộ từ tài khoản Zalo đã kết nối.")

@router.patch("/groups/{group_id}")
def patch_group(group_id: str, payload: dict, db: Session = Depends(get_db)):
    item = db.get(Group, group_id)
    if not item: raise HTTPException(404, "Không tìm thấy nhóm")
    if "account_id" in payload:
        account_id = payload.get("account_id") or None
        if account_id and not db.get(Account, account_id): raise HTTPException(400, "Tài khoản không tồn tại")
        current_cam = db.get(CAM, item.cam_id) if item.cam_id else None
        if current_cam and current_cam.account_id and account_id and current_cam.account_id != account_id:
            raise HTTPException(409, "Tài khoản không khớp với KAM hiện tại. Hãy đổi KAM hoặc cập nhật tài khoản phụ trách trước.")
        item.account_id = account_id
    if "cam_id" in payload:
        cam_id = payload.get("cam_id") or None
        cam = db.get(CAM, cam_id) if cam_id else None
        if cam_id and not cam: raise HTTPException(400, "CAM không tồn tại")
        if cam:
            count = db.query(Group).filter(Group.cam_id == cam.id, Group.is_active == True, Group.id != item.id).count()
            if count >= cam.max_groups: raise HTTPException(409, f"KAM đã đạt giới hạn {cam.max_groups} nhóm")
            if item.account_id and cam.account_id and item.account_id != cam.account_id: raise HTTPException(409, "KAM này đang gán với tài khoản Zalo khác")
            if cam.account_id: item.account_id = cam.account_id
        item.cam_id = cam_id
    if "name" in payload and str(payload["name"]).strip(): item.name = str(payload["name"]).strip()
    if "is_lead_source" in payload:
        is_lead_source = bool(payload["is_lead_source"])
        if is_lead_source and not item.account_id:
            raise HTTPException(400, "Nhóm Lead phải được gán vào một tài khoản Zalo trước.")
        item.is_lead_source = is_lead_source
    log(db, "group.updated", f"Đã cập nhật ánh xạ nhóm {item.name}.", entity_type="group", entity_id=item.id)
    db.commit()
    return {"id": item.id, "external_id": item.external_id, "name": item.name, "account_id": item.account_id, "cam_id": item.cam_id}

@router.delete("/groups/{group_id}")
def delete_group(group_id: str, db: Session = Depends(get_db)):
    group = db.get(Group, group_id)
    if not group:
        raise HTTPException(404, "Không tìm thấy nhóm")
    _remove_group_records(db, [group_id])
    db.commit()
    return {"ok": True}


@router.delete("/groups")
def delete_all_groups(db: Session = Depends(get_db)):
    group_ids = [row[0] for row in db.query(Group.id).all()]
    _remove_group_records(db, group_ids)
    db.commit()
    return {"ok": True, "deleted": len(group_ids)}


@router.get("/shops")
def list_shops(db: Session = Depends(get_db)):
    rows = db.query(Shop).order_by(Shop.name).all()
    return [{"id": x.id, "name": x.name, "platform": x.platform, "shop_url": x.shop_url, "owner_zalo_url": x.owner_zalo_url, "group_id": x.group_id, "cam_id": x.cam_id,
             "group_name": db.get(Group, x.group_id).name if x.group_id and db.get(Group, x.group_id) else "—",
             "cam_name": db.get(CAM, x.cam_id).name if x.cam_id and db.get(CAM, x.cam_id) else "—", "contact_name": x.contact_name, "notes": x.notes} for x in rows]

@router.post("/shops")
def create_shop(payload: ShopCreate, db: Session = Depends(get_db)):
    data = payload.model_dump()
    if data.get("group_id") and not data.get("cam_id"):
        group = db.get(Group, data["group_id"]); data["cam_id"] = group.cam_id if group else None
    item = Shop(id=str(uuid.uuid4()), **data)
    db.add(item); log(db, "shop.created", f"Đã thêm shop {item.name}.", entity_type="shop", entity_id=item.id); db.commit()
    return {"id": item.id, "name": item.name}

@router.get("/lead-intake")
def list_lead_intake(status: str = "pending", limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db)):
    query = db.query(TaskIntake)
    if status != "all": query = query.filter(TaskIntake.status == status)
    rows = query.order_by(desc(TaskIntake.created_at)).limit(limit).all()
    result = []
    for item in rows:
        group = db.get(Group, item.group_id) if item.group_id else None
        account = db.get(Account, item.account_id)
        result.append({
            "id": item.id, "account_id": item.account_id, "account_name": account.name if account else "—",
            "group_id": item.group_id, "group_name": group.name if group else "Nhóm Lead không còn trong danh mục",
            "sender_name": item.sender_name, "content": item.content,
            "suggested_title": item.suggested_title, "suggested_task_type": item.suggested_task_type,
            "suggested_priority": item.suggested_priority, "suggested_shop_name": item.suggested_shop_name,
            "suggested_platform": item.suggested_platform, "suggested_deadline": item.suggested_deadline, "status": item.status,
            "created_task_id": item.created_task_id, "created_at": item.created_at,
        })
    return result

@router.post("/lead-intake/{intake_id}/convert")
async def convert_lead_intake(intake_id: str, payload: LeadIntakeConvert, db: Session = Depends(get_db)):
    intake = db.get(TaskIntake, intake_id)
    if not intake: raise HTTPException(404, "Không tìm thấy lead intake")
    if intake.status != "pending": raise HTTPException(409, f"Lead intake đã ở trạng thái {intake.status}")
    if payload.task_type not in {x["key"] for x in list_task_types()}: raise HTTPException(400, "Task type chưa được đăng ký")
    data = payload.model_dump()
    shop = db.get(Shop, data["shop_id"]) if data.get("shop_id") else None
    if data.get("shop_id") and not shop: raise HTTPException(400, "Shop không tồn tại")
    selected_groups: list[Group] = []
    routing_reason = ""
    if shop:
        owner_ref = (shop.owner_zalo_url or "").strip()
        owner_token = owner_ref.rstrip("/").split("/")[-1].split("?")[0].strip()
        owner_digits = re.sub(r"\D", "", owner_token)
        possible_ids = {owner_token, owner_digits} - {""}
        # A zalo.me URL commonly contains a phone number, not the internal UID.
        # Resolve it through the connected account's supported zca-js findUser API.
        if owner_digits:
            account_ids = [row[0] for row in db.query(Account.id).filter(Account.status == "connected").all()]
            async with httpx.AsyncClient(timeout=20) as client:
                for account_id in account_ids:
                    try:
                        response = await client.post(
                            f"{settings.gateway_base_url}/accounts/{account_id}/users/lookup",
                            json={"phone": owner_digits}, headers={"X-Gateway-Key": settings.gateway_secret}
                        )
                        if response.is_success:
                            uid = str(response.json().get("uid") or "").strip()
                            if uid: possible_ids.add(uid)
                    except httpx.RequestError:
                        continue
        if possible_ids:
            matches = db.query(Group).filter(Group.is_active == True, Group.is_lead_source == False).all()
            selected_groups = [g for g in matches if possible_ids.intersection(set(str(x) for x in (g.member_ids or [])))]
            if selected_groups: routing_reason = "matched_shop_owner_group"
        if not selected_groups and shop.group_id:
            fallback = db.get(Group, shop.group_id)
            if fallback and fallback.is_active and not fallback.is_lead_source:
                selected_groups = [fallback]
                routing_reason = "shop_configured_group_fallback"
        if not selected_groups: routing_reason = "shop_known_owner_group_unresolved"
    if not selected_groups:
        # Missing/unknown shop or unresolved ownership: broadcast to every eligible group
        # managed by an active KAM, deduplicated by group ID.
        selected_groups = db.query(Group).join(CAM, Group.cam_id == CAM.id).filter(
            Group.is_active == True, Group.is_lead_source == False, CAM.is_active == True
        ).order_by(Group.name.asc()).all()
        routing_reason = "broadcast_all_active_kam_groups"
    eligible = []
    for group in selected_groups:
        account = db.get(Account, group.account_id) if group.account_id else None
        kam = db.get(CAM, group.cam_id) if group.cam_id else None
        if group.is_active and not group.is_lead_source and group.external_id and not group.external_id.startswith("DEMO-") and account and account.status == "connected" and kam and kam.is_active:
            if group.id not in {g.id for g in eligible}: eligible.append(group)
    if not eligible:
        raise HTTPException(409, "Không tìm thấy nhóm đích hợp lệ. Hãy kiểm tra shop, thành viên nhóm, ánh xạ KAM và tài khoản Zalo đang kết nối.")
    group_ids = [g.id for g in eligible]
    first = eligible[0]
    details = {
        "lead_message": intake.content, "lead_sender": intake.sender_name,
        "lead_source_group": intake.group_id, "lead_source_message_id": intake.external_message_id,
        "distribution_type": "specific" if shop and routing_reason == "matched_shop_owner_group" else "common",
        "group_ids": group_ids, "cam_ids": list(dict.fromkeys(g.cam_id for g in eligible if g.cam_id)),
        "lead_routing_reason": routing_reason, "lead_owner_zalo_url": shop.owner_zalo_url if shop else "",
    }
    task = Task(id=str(uuid.uuid4()), title=data["title"].strip(), task_type=data["task_type"],
        description=data.get("description") or intake.content, priority=data.get("priority") or "normal",
        shop_id=shop.id if shop else None, group_id=first.id, cam_id=first.cam_id, account_id=first.account_id,
        deadline=data.get("deadline") or intake.suggested_deadline, drive_folder_id=data.get("drive_folder_id") or "", details=details)
    db.add(task); intake.status = "converted"; intake.created_task_id = task.id
    log(db, "lead_intake.converted", f"Đã chuyển Lead thành task '{task.title}', định tuyến {len(eligible)} nhóm ({routing_reason}).", entity_type="task", entity_id=task.id)
    db.commit()
    result = _task(task, db); result["routing_reason"] = routing_reason
    return result

@router.post("/lead-intake/{intake_id}/dismiss")
def dismiss_lead_intake(intake_id: str, db: Session = Depends(get_db)):
    item = db.get(TaskIntake, intake_id)
    if not item: raise HTTPException(404, "Không tìm thấy lead intake")
    if item.status != "pending": raise HTTPException(409, f"Lead intake đã ở trạng thái {item.status}")
    item.status = "dismissed"
    log(db, "lead_intake.dismissed", f"Đã bỏ qua lead từ {item.sender_name}.", entity_type="lead_intake", entity_id=item.id)
    db.commit()
    return {"ok": True, "status": item.status}

@router.get("/tasks")
def list_tasks(status: str | None = None, cam_id: str | None = None, q: str | None = None, limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db)):
    query = db.query(Task)
    if status: query = query.filter(Task.status == status)
    if cam_id: query = query.filter(Task.cam_id == cam_id)
    if q: query = query.filter(Task.title.ilike(f"%{q}%"))
    return [_task(t, db) for t in query.order_by(Task.deadline.asc().nullslast(), desc(Task.created_at)).limit(limit).all()]

@router.post("/tasks")
def create_task(payload: TaskCreate, db: Session = Depends(get_db)):
    if payload.task_type not in {x["key"] for x in list_task_types()}:
        raise HTTPException(400, "Task type chưa được đăng ký")

    data = payload.model_dump()
    send_mode = (data.pop("send_mode", "immediate") or "immediate").strip().lower()
    send_at = data.pop("send_at", None)
    message_count = int(data.pop("message_count", 1) or 1)
    message_interval_seconds = int(data.pop("message_interval_seconds", 86400) or 86400)
    if not 1 <= message_count <= 10000:
        raise HTTPException(400, "Số tin nhắn phải từ 1 đến 10.000.")
    if not 5 <= message_interval_seconds <= 2592000:
        raise HTTPException(400, "Khoảng cách giữa các tin phải từ 5 giây đến 30 ngày.")
    if send_mode not in {"immediate", "scheduled"}: raise HTTPException(400, "send_mode không hợp lệ")
    now_utc = datetime.now(timezone.utc)
    if send_mode == "immediate": send_at = now_utc
    elif not send_at: raise HTTPException(400, "Vui lòng chọn thời điểm gửi")
    elif not data.get("deadline"): raise HTTPException(400, "Cần đặt deadline khi lên lịch gửi để kiểm tra thời điểm gửi không vượt hạn.")
    if send_at and send_at.tzinfo is None: send_at = send_at.replace(tzinfo=timezone.utc)
    if send_at and data.get("deadline"):
        deadline_value = data["deadline"]
        if deadline_value.tzinfo is None: deadline_value = deadline_value.replace(tzinfo=timezone.utc)
        if send_at > deadline_value: raise HTTPException(400, "Thời điểm gửi không được sau deadline")
        last_message_at = send_at + timedelta(seconds=(message_count - 1) * message_interval_seconds)
        if last_message_at > deadline_value:
            raise HTTPException(400, "Lịch gửi không vừa khoảng thời gian đến deadline. Hãy giảm số tin hoặc rút ngắn khoảng cách.")
    elif message_count > 1:
        raise HTTPException(400, "Cần đặt deadline khi cấu hình gửi nhiều tin nhắn.")
    if send_at and send_at < now_utc - timedelta(minutes=1): raise HTTPException(400, "Thời điểm gửi không thể ở quá khứ")
    distribution_type = (data.pop("distribution_type", None) or "specific").strip().lower()
    requested_group_ids = data.pop("group_ids", []) or []
    requested_cam_ids = data.pop("cam_ids", []) or []
    details = dict(data.get("details") or {})

    if distribution_type not in {"specific", "common"}:
        raise HTTPException(400, "distribution_type phải là specific hoặc common")

    shop = db.get(Shop, data["shop_id"]) if data.get("shop_id") else None
    if data.get("shop_id") and not shop:
        raise HTTPException(400, "Shop không tồn tại")

    if distribution_type == "common":
        cam_ids = list(dict.fromkeys(str(value) for value in requested_cam_ids if value))
        if not cam_ids:
            raise HTTPException(400, "Vui lòng chọn ít nhất một KAM cho nhiệm vụ chung")
        cams = db.query(CAM).filter(CAM.id.in_(cam_ids)).all()
        cam_by_id = {cam.id: cam for cam in cams}
        missing_cams = [cam_id for cam_id in cam_ids if cam_id not in cam_by_id]
        inactive_cams = [cam_id for cam_id in cam_ids if cam_id in cam_by_id and not cam_by_id[cam_id].is_active]
        if missing_cams or inactive_cams:
            raise HTTPException(409, "Một hoặc nhiều KAM không tồn tại hoặc đang bị khóa")
        candidate_groups = db.query(Group).filter(
            Group.cam_id.in_(cam_ids), Group.is_active == True
        ).order_by(Group.name.asc()).all()
    else:
        cam_ids = []
        if not requested_group_ids:
            legacy_group_id = data.get("group_id") or (shop.group_id if shop else None)
            requested_group_ids = [legacy_group_id] if legacy_group_id else []
        requested_group_ids = list(dict.fromkeys(str(value) for value in requested_group_ids if value))
        if not requested_group_ids:
            raise HTTPException(400, "Vui lòng chọn ít nhất một nhóm Zalo cho nhiệm vụ riêng")
        candidate_groups = db.query(Group).filter(Group.id.in_(requested_group_ids)).all()
        found_ids = {group.id for group in candidate_groups}
        if any(group_id not in found_ids for group_id in requested_group_ids):
            raise HTTPException(400, "Một hoặc nhiều nhóm Zalo không tồn tại")

    # Only real, active, connected destinations become recipients. This also
    # prevents creating a task that can never be delivered to any Zalo group.
    eligible_groups = []
    skipped_group_ids = []
    seen_group_ids = set()
    for group in candidate_groups:
        if group.id in seen_group_ids:
            continue
        seen_group_ids.add(group.id)
        account = db.get(Account, group.account_id) if group.account_id else None
        kam = db.get(CAM, group.cam_id) if group.cam_id else None
        eligible = (
            group.is_active
            and not group.is_lead_source  # nhóm Lead là nhóm nội bộ, không nhận tin giao việc cho shop
            and bool(group.external_id)
            and not group.external_id.startswith("DEMO-")
            and account is not None
            and account.status == "connected"
            and kam is not None
            and kam.is_active
        )
        if eligible:
            eligible_groups.append(group)
        else:
            skipped_group_ids.append(group.id)

    if not eligible_groups:
        if distribution_type == "common":
            raise HTTPException(409, "Các KAM đã chọn chưa có nhóm Zalo hoạt động được ánh xạ với tài khoản đang kết nối.")
        raise HTTPException(409, "Nhóm đã chọn không hoạt động hoặc tài khoản Zalo chưa kết nối/thiếu Group ID thật.")

    # The queue sends one message per min_send_interval, so one round of this task (one
    # message to every target group) needs at least groups x interval to leave the queue.
    # A shorter task interval would stack rounds in the same groups.
    min_row = db.get(Setting, "min_send_interval_ms")
    send_gap_seconds = max(5000, int((min_row.value if min_row else "12000") or "12000")) / 1000
    round_seconds = int(len(eligible_groups) * send_gap_seconds + 0.999)
    if message_count > 1:
        if message_interval_seconds < round_seconds:
            raise HTTPException(400, f"Khoảng cách giữa các tin phải từ {round_seconds} giây trở lên: hàng gửi cần "
                                     f"{len(eligible_groups)} nhóm x {send_gap_seconds:g} giây để gửi xong một lượt.")
        deadline_value = data["deadline"] if data["deadline"].tzinfo else data["deadline"].replace(tzinfo=timezone.utc)
        if send_at + timedelta(seconds=(message_count - 1) * message_interval_seconds + round_seconds) > deadline_value:
            raise HTTPException(400, "Lịch gửi không kịp gửi hết trước deadline (đã tính thời gian hàng gửi). "
                                     "Hãy giảm số tin hoặc rút ngắn khoảng cách.")

    target_ids = [group.id for group in eligible_groups]
    first_group = eligible_groups[0]
    details.update({
        "send_mode": send_mode, "send_at": send_at.isoformat() if send_at else None, "initial_message_queued": False,
        "message_count": message_count,
        "message_interval_seconds": message_interval_seconds,
        "message_schedule_next_index": 0,
        "distribution_type": distribution_type,
        "cam_ids": cam_ids,
        "group_ids": target_ids,
        "skipped_group_ids": skipped_group_ids,
    })

    data["details"] = details
    data["group_id"] = first_group.id
    data["cam_id"] = first_group.cam_id
    data["account_id"] = first_group.account_id

    item = Task(id=str(uuid.uuid4()), **data)
    db.add(item)
    log(
        db, "task.created",
        f"Đã tạo nhiệm vụ: {item.title}. Phân phối tới {len(eligible_groups)} nhóm Zalo.",
        entity_type="task", entity_id=item.id
    )
    if skipped_group_ids:
        log(
            db, "task.recipients_skipped",
            f"Bỏ qua {len(skipped_group_ids)} nhóm không hoạt động hoặc tài khoản chưa kết nối.",
            "warning", "task", item.id
        )
    db.commit()
    return _task(item, db)

def _task_outbox_cancel(db: Session, task_id: str, reason: str):
    """Cancel queued task messages that have not started sending."""
    rows = db.query(Outbox).filter(
        Outbox.task_id == task_id,
        Outbox.state.in_(["pending", "approved", "failed"])
    ).all()
    for row in rows:
        row.state = "cancelled"
        row.last_error = reason
    return len(rows)

def _task_deadline_expired(task: Task, now: datetime | None = None) -> bool:
    if not task.deadline:
        return False
    now = now or datetime.now(timezone.utc)
    deadline = task.deadline
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    return now >= deadline + timedelta(hours=24)

def _cancel_expired_task(db: Session, task: Task, now: datetime | None = None) -> bool:
    if task.status in {"completed", "cancelled", "failed"} or not _task_deadline_expired(task, now):
        return False
    task.status = "cancelled"
    cancelled_count = _task_outbox_cancel(
        db, task.id, "Nhiệm vụ tự động hủy sau 24 giờ kể từ deadline; tin nhắn chưa gửi đã bị hủy."
    )
    log(
        db, "task.auto_cancelled",
        f"Nhiệm vụ '{task.title}' tự động hủy sau 24 giờ quá deadline. Đã hủy {cancelled_count} tin nhắn chưa gửi.",
        "warning", "task", task.id
    )
    return True


def _delete_task_records(db: Session, task_ids: list[str]):
    if not task_ids:
        return
    db.query(Outbox).filter(
        Outbox.task_id.in_(task_ids),
        Outbox.state.in_(["pending", "approved", "failed"])
    ).update({Outbox.state: "cancelled", Outbox.last_error: "Nhiệm vụ đã bị xóa; tin nhắn chưa gửi đã bị hủy."}, synchronize_session=False)
    db.query(Outbox).filter(Outbox.task_id.in_(task_ids)).update({Outbox.task_id: None}, synchronize_session=False)
    db.query(TaskIntake).filter(TaskIntake.created_task_id.in_(task_ids)).update({TaskIntake.created_task_id: None}, synchronize_session=False)
    for task_id in task_ids:
        evidence_dir = Path(settings.storage_dir) / "evidence" / task_id
        if evidence_dir.exists():
            shutil.rmtree(evidence_dir, ignore_errors=True)
    db.query(Task).filter(Task.id.in_(task_ids)).delete(synchronize_session=False)


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if not task:
        raise HTTPException(404, "Không tìm thấy nhiệm vụ")
    _delete_task_records(db, [task_id])
    log(db, "task.deleted", f"Đã xóa nhiệm vụ {task.title}.", entity_type="task", entity_id=task_id)
    db.commit()
    return {"ok": True}


@router.delete("/tasks")
def delete_all_tasks(db: Session = Depends(get_db)):
    task_ids = [row[0] for row in db.query(Task.id).all()]
    _delete_task_records(db, task_ids)
    log(db, "tasks.deleted_all", f"Đã xóa toàn bộ {len(task_ids)} nhiệm vụ.", entity_type="task", entity_id="all")
    db.commit()
    return {"ok": True, "deleted": len(task_ids)}


@router.patch("/tasks/{task_id}")
def patch_task(task_id: str, payload: TaskPatch, db: Session = Depends(get_db)):
    item = db.get(Task, task_id)
    if not item:
        raise HTTPException(404, "Không tìm thấy task")
    updates = payload.model_dump(exclude_unset=True)
    if item.status not in {"completed", "cancelled", "failed"} and _cancel_expired_task(db, item):
        db.commit()
        raise HTTPException(409, "Nhiệm vụ đã quá deadline hơn 24 giờ và được tự động hủy.")
    if updates.get("status") == "completed":
        proposed_deadline = updates.get("deadline", item.deadline)
        if proposed_deadline is not None:
            if proposed_deadline.tzinfo is None:
                proposed_deadline = proposed_deadline.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= proposed_deadline + timedelta(hours=24):
                item.status = "cancelled"
                cancelled_count = _task_outbox_cancel(
                    db, item.id,
                    "Nhiệm vụ đã quá deadline hơn 24 giờ; không thể đánh dấu hoàn thành sau thời điểm tự hủy."
                )
                log(
                    db, "task.auto_cancelled",
                    f"Nhiệm vụ '{item.title}' tự động hủy; yêu cầu hoàn thành đến sau thời hạn tự hủy. Đã hủy {cancelled_count} tin nhắn chưa gửi.",
                    "warning", "task", item.id
                )
                db.commit()
                raise HTTPException(409, "Nhiệm vụ đã quá deadline hơn 24 giờ và được tự động hủy.")
    if "status" in updates and updates["status"] not in ALLOWED_TASK_STATES:
        raise HTTPException(400, "Trạng thái không hợp lệ")
    if updates.get("status") == "completed" and item.task_type == "price_check" and not item.evidence_path:
        raise HTTPException(409, "Task đối chiếu giá cần có ảnh minh chứng trước khi đánh dấu hoàn thành.")

    old_status = item.status
    for key, value in updates.items():
        setattr(item, key, value)

    if item.status not in {"completed", "cancelled", "failed"} and _cancel_expired_task(db, item):
        db.commit()
        raise HTTPException(409, "Deadline mới đã quá hạn hơn 24 giờ; nhiệm vụ được tự động hủy.")

    if item.status in {"completed", "cancelled", "failed"}:
        count = _task_outbox_cancel(
            db, item.id,
            f"Nhiệm vụ đã chuyển sang trạng thái {item.status}; tin nhắn chưa gửi đã bị hủy."
        )
        if item.status == "cancelled":
            log(db, "task.cancelled", f"Đã hủy nhiệm vụ '{item.title}' và {count} tin nhắn chưa gửi.", entity_type="task", entity_id=item.id)

    log(db, "task.updated", f"Task '{item.title}' đổi trạng thái {old_status} → {item.status}.", entity_type="task", entity_id=item.id)
    db.commit()
    if item.source_sheet_id and item.source_sheet_row and "status" in updates:
        try:
            update_sheet_status(item.source_sheet_id, item.source_sheet_tab or "Tasks", item.source_sheet_row, item.status)
        except Exception as exc:
            log(db, "sheets.sync_failed", f"Không cập nhật được Google Sheets: {exc}", "warning", "task", item.id)
            db.commit()
    sheet = (item.details or {}).get("s2s_sheet") if item.task_type == "s2s_pricing" else None
    if sheet and item.status == "completed" and old_status != "completed":
        try:
            written, skipped = mark_competitive(sheet["url"], sheet["status_col"], sheet.get("item_col"), item.details.get("s2s_items") or [])
            log(db, "s2s.sheet_updated", f"S2S '{item.title}': đã ghi Competitive cho {written} SKU trên Google Sheet."
                + (f" Bỏ qua {len(skipped)}: {'; '.join(skipped)}." if skipped else ""), "warning" if skipped else "info", "task", item.id)
        except Exception as exc:
            log(db, "s2s.sheet_failed", f"S2S '{item.title}': không ghi được Competitive lên Google Sheet: {exc}", "warning", "task", item.id)
        db.commit()
    return _task(item, db)


@router.post("/tasks/{task_id}/draft-message")
def draft_task_message(task_id: str, db: Session = Depends(get_db)):
    item = db.get(Task, task_id)
    if not item:
        raise HTTPException(404, "Không tìm thấy task")
    if item.status in {"completed", "cancelled", "failed"}:
        raise HTTPException(409, f"Không thể tạo tin nhắn cho nhiệm vụ ở trạng thái {item.status}")
    if _cancel_expired_task(db, item):
        db.commit()
        raise HTTPException(409, "Nhiệm vụ đã quá deadline hơn 24 giờ và được tự động hủy.")

    details = item.details or {}
    target_group_ids = details.get("group_ids", []) if isinstance(details, dict) else []
    if not isinstance(target_group_ids, list) or not target_group_ids:
        target_group_ids = [item.group_id] if item.group_id else []
    target_group_ids = list(dict.fromkeys(str(value) for value in target_group_ids if value))
    if not target_group_ids:
        raise HTTPException(400, "Nhiệm vụ chưa được gán nhóm Zalo.")

    definition = get_task_type(item.task_type)
    shop = db.get(Shop, item.shop_id) if item.shop_id else None
    context = dict(details) if isinstance(details, dict) else {}
    context.update({"task_title": item.title, "shop_name": shop.name if shop else "shop"})
    content = definition.build_shop_message(context) if definition.build_shop_message else f"Chào shop, bên mình cần hỗ trợ xử lý nhiệm vụ: {item.title}. {item.description}".strip()

    created = []
    existing = []
    skipped = []
    for group_id in target_group_ids:
        group = db.get(Group, group_id)
        account = db.get(Account, group.account_id) if group and group.account_id else None
        if (
            not group or not group.is_active or not group.external_id
            or group.external_id.startswith("DEMO-")
            or not account or account.status != "connected"
        ):
            skipped.append(group_id)
            continue

        duplicate = db.query(Outbox).filter(
            Outbox.task_id == item.id,
            Outbox.account_id == group.account_id,
            Outbox.thread_id == group.external_id,
            Outbox.state.in_(["pending", "approved", "processing", "sent", "unknown"])
        ).first()
        if duplicate:
            existing.append({"outbox_id": duplicate.id, "group_id": group.id, "group_name": group.name, "state": duplicate.state})
            continue

        outbox = Outbox(
            id=str(uuid.uuid4()), request_id=str(uuid.uuid4()),
            account_id=group.account_id, thread_id=group.external_id,
            thread_type="group", content=content, task_id=item.id, purpose="task_initial", state="pending"
        )
        db.add(outbox)
        created.append({"outbox_id": outbox.id, "group_id": group.id, "group_name": group.name, "state": outbox.state})

    if not created and not existing:
        raise HTTPException(409, "Không có nhóm Zalo nào sẵn sàng nhận tin nhắn. Hãy kiểm tra trạng thái nhóm và tài khoản.")
    if item.status in {"new", "in_progress", "overdue"} and created:
        item.status = "queued"

    log(
        db, "outbox.task_draft_created",
        f"Đã tạo {len(created)} bản nháp cho task '{item.title}'. Chờ người vận hành duyệt.",
        entity_type="task", entity_id=item.id
    )
    if skipped:
        log(db, "task.message_targets_skipped", f"Bỏ qua {len(skipped)} nhóm chưa sẵn sàng khi tạo bản nháp.", "warning", "task", item.id)
    db.commit()
    all_items = created + existing
    return {
        "outbox_id": created[0]["outbox_id"] if created else existing[0]["outbox_id"],
        "outbox_ids": [entry["outbox_id"] for entry in all_items],
        "created": len(created), "existing": len(existing),
        "skipped_group_ids": skipped, "recipients": all_items,
        "state": "pending" if created else "existing", "content": content
    }

@router.post("/accounts/{account_id}/groups/preview")
async def preview_account_groups(account_id: str, db: Session = Depends(get_db)):
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(404, "Không tìm thấy tài khoản")
    if account.status != "connected":
        raise HTTPException(409, "Tài khoản Zalo chưa kết nối. Hãy đăng nhập tài khoản trước khi đồng bộ nhóm.")
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(f"{settings.gateway_base_url}/accounts/{account_id}/groups/sync", headers={"X-Gateway-Key": settings.gateway_secret})
            response.raise_for_status()
            remote_groups = response.json().get("groups", [])
    except httpx.HTTPStatusError as exc:
        raise HTTPException(exc.response.status_code, f"Zalo Gateway không thể lấy danh sách nhóm: {exc.response.text}")
    except httpx.RequestError as exc:
        raise HTTPException(503, f"Không kết nối được Zalo Gateway: {exc}")
    existing_ids = {row[0] for row in db.query(Group.external_id).filter(Group.account_id == account_id).all()}
    return [{"external_id": str(item.get("external_id") or ""), "name": str(item.get("name") or "Nhóm Zalo"),
             "already_saved": str(item.get("external_id") or "") in existing_ids}
            for item in remote_groups if str(item.get("external_id") or "").strip()]


@router.post("/accounts/{account_id}/sync-groups")
async def sync_account_groups(account_id: str, payload: dict | None = None, db: Session = Depends(get_db)):
    account = db.get(Account, account_id)
    if not account: raise HTTPException(404, "Không tìm thấy tài khoản")
    if account.status != "connected":
        raise HTTPException(409, "Tài khoản Zalo chưa kết nối. Hãy đăng nhập tài khoản trước khi đồng bộ nhóm.")
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(f"{settings.gateway_base_url}/accounts/{account_id}/groups/sync", headers={"X-Gateway-Key": settings.gateway_secret})
            response.raise_for_status()
            remote_groups = response.json().get("groups", [])
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("error") or exc.response.text
        except Exception:
            detail = exc.response.text
        raise HTTPException(exc.response.status_code, f"Zalo Gateway không thể đồng bộ nhóm: {detail}")
    except httpx.RequestError as exc:
        raise HTTPException(503, f"Không kết nối được Zalo Gateway: {exc}")
    selected_ids = payload.get("selected_external_ids") if isinstance(payload, dict) else None
    if selected_ids is not None:
        selected_set = {str(value) for value in selected_ids}
        remote_groups = [item for item in remote_groups if str(item.get("external_id") or "") in selected_set]
    cam = db.query(CAM).filter(CAM.account_id == account_id).first()
    added = updated = skipped = 0
    for remote in remote_groups:
        external_id = str(remote.get("external_id") or "").strip()
        if not external_id: continue
        group = db.query(Group).filter(Group.external_id == external_id).first()
        if group:
            if group.account_id and group.account_id != account_id:
                skipped += 1
                continue
            group.name = str(remote.get("name") or group.name)
            group.member_ids = [str(v) for v in (remote.get("member_ids") or []) if str(v)]
            group.account_id = account_id
            if cam and not group.cam_id: group.cam_id = cam.id
            updated += 1
            continue
        if cam:
            active_count = db.query(Group).filter(Group.cam_id == cam.id, Group.is_active == True).count()
            if active_count >= cam.max_groups:
                skipped += 1
                continue
        db.add(Group(id=str(uuid.uuid4()), external_id=external_id, name=str(remote.get("name") or f"Zalo group {external_id}"), account_id=account_id, cam_id=cam.id if cam else None, member_ids=[str(v) for v in (remote.get("member_ids") or []) if str(v)]))
        added += 1
    log(db, "zalo.groups_synced", f"Đồng bộ nhóm {account.name}: mới {added}, cập nhật {updated}, bỏ qua {skipped} do trùng tài khoản hoặc giới hạn KAM.", entity_type="account", entity_id=account_id)
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "total_from_zalo": len(remote_groups)}

@router.post("/tasks/{task_id}/evidence")
def upload_evidence(task_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    item = db.get(Task, task_id)
    if not item: raise HTTPException(404, "Không tìm thấy task")
    allowed = {"image/png", "image/jpeg", "image/webp"}
    if file.content_type not in allowed: raise HTTPException(400, "Chỉ nhận PNG, JPG hoặc WEBP")
    base = Path(settings.storage_dir) / "evidence" / task_id
    base.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "evidence.png").suffix.lower() or ".png"
    dest = base / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}{suffix}"
    with dest.open("wb") as out: shutil.copyfileobj(file.file, out)
    item.evidence_path = str(dest)
    drive_url = ""
    folder_id = item.drive_folder_id or settings.google_default_drive_folder_id
    if folder_id and settings.google_service_account_file:
        try:
            _, drive_url = upload_drive_file(str(dest), folder_id, dest.name)
            item.evidence_drive_url = drive_url
        except Exception as exc:
            log(db, "drive.upload_failed", f"Upload Drive thất bại: {exc}", "warning", "task", item.id)
    item.status = "needs_review" if item.status != "completed" else item.status
    log(db, "task.evidence_uploaded", f"Đã tải minh chứng lên cho task '{item.title}'.", entity_type="task", entity_id=item.id)
    db.commit()
    return {"ok": True, "path": str(dest), "url": f"/api/evidence/{task_id}/{dest.name}", "drive_url": drive_url, "task": _task(item, db)}

@router.get("/evidence/{task_id}/{filename}")
def get_evidence(task_id: str, filename: str):
    path = Path(settings.storage_dir) / "evidence" / task_id / Path(filename).name
    if not path.exists(): raise HTTPException(404, "Không tìm thấy file")
    return FileResponse(path)

@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db)):
    rows = db.query(Conversation).order_by(desc(Conversation.last_message_at)).limit(300).all()
    return [_conversation(x, db) for x in rows]

@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: str, db: Session = Depends(get_db)):
    convo = db.get(Conversation, conversation_id)
    if not convo: raise HTTPException(404, "Không tìm thấy hội thoại")
    convo.unread_count = 0; db.commit()
    rows = db.query(Message).filter(Message.conversation_id == conversation_id).order_by(Message.created_at).all()
    return [{"id": x.id, "sender_name": x.sender_name, "content": x.content, "is_outbound": x.is_outbound, "delivery_state": x.delivery_state, "created_at": x.created_at} for x in rows]

@router.post("/outbox")
def create_outbox(payload: OutboxCreate, db: Session = Depends(get_db)):
    account = db.get(Account, payload.account_id)
    if not account: raise HTTPException(400, "Tài khoản không tồn tại")
    if payload.thread_type not in {"group", "user"}: raise HTTPException(400, "thread_type phải là group hoặc user")
    if not payload.content.strip(): raise HTTPException(400, "Nội dung không được để trống")
    item = Outbox(id=str(uuid.uuid4()), request_id=str(uuid.uuid4()), account_id=payload.account_id, thread_id=payload.thread_id,
                  thread_type=payload.thread_type, content=payload.content.strip(), mentions=payload.mentions, task_id=payload.task_id, state="pending")
    db.add(item); log(db, "outbox.created", "Tin nhắn đã được lưu ở trạng thái chờ duyệt; chưa gửi tới Zalo.", entity_type="outbox", entity_id=item.id); db.commit()
    return {"id": item.id, "request_id": item.request_id, "state": item.state}

@router.get("/outbox")
def list_outbox(db: Session = Depends(get_db)):
    rows = db.query(Outbox).order_by(desc(Outbox.created_at)).limit(300).all()
    return [{"id": x.id, "request_id": x.request_id, "account_id": x.account_id, "account_name": db.get(Account, x.account_id).name if db.get(Account, x.account_id) else "—",
             "thread_id": x.thread_id, "thread_type": x.thread_type, "content": x.content, "task_id": x.task_id,
             "task_title": db.get(Task, x.task_id).title if x.task_id and db.get(Task, x.task_id) else "",
             "state": x.state, "attempt_count": x.attempt_count, "last_error": x.last_error, "created_at": x.created_at} for x in rows]

@router.post("/outbox/{outbox_id}/approve")
def approve_outbox(outbox_id: str, db: Session = Depends(get_db)):
    item = db.get(Outbox, outbox_id)
    if not item: raise HTTPException(404, "Không tìm thấy tin nhắn")
    if item.state not in {"pending", "failed"}: raise HTTPException(409, f"Không thể duyệt trạng thái {item.state}")
    if item.task_id:
        linked_task = db.get(Task, item.task_id)
        if not linked_task or linked_task.status in {"completed", "cancelled", "failed"}:
            item.state = "cancelled"
            item.last_error = "Nhiệm vụ không còn hoạt động; không thể duyệt gửi tin nhắn."
            db.commit()
            raise HTTPException(409, "Nhiệm vụ đã kết thúc/hủy; tin nhắn này đã bị hủy.")
        if _cancel_expired_task(db, linked_task):
            db.commit()
            raise HTTPException(409, "Nhiệm vụ đã quá deadline hơn 24 giờ và được tự động hủy.")
    account = db.get(Account, item.account_id)
    if not account or account.status != "connected": raise HTTPException(409, "Tài khoản Zalo chưa kết nối")
    if item.thread_type == "group":
        group = db.query(Group).filter(Group.external_id == item.thread_id).first()
        if not group or item.thread_id.startswith("DEMO-"):
            raise HTTPException(409, "Group ID chưa được đồng bộ/ánh xạ từ Zalo. Không thể duyệt gửi tới nhóm chưa xác thực.")
        if group.account_id != item.account_id:
            raise HTTPException(409, "Nhóm này không được ánh xạ cho tài khoản gửi đã chọn.")
    item.state = "approved"; item.last_error = ""; log(db, "outbox.approved", "Tin nhắn đã được duyệt và đưa vào hàng đợi gửi.", entity_type="outbox", entity_id=item.id); db.commit()
    return {"ok": True, "state": item.state}

@router.post("/outbox/{outbox_id}/cancel")
def cancel_outbox(outbox_id: str, db: Session = Depends(get_db)):
    item = db.get(Outbox, outbox_id)
    if not item: raise HTTPException(404, "Không tìm thấy tin nhắn")
    if item.state in {"processing", "sent", "unknown"}: raise HTTPException(409, "Không thể hủy khi đang xử lý hoặc chưa rõ kết quả")
    item.state = "cancelled"; db.commit(); return {"ok": True}

@router.get("/logs")
def list_logs(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.query(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(limit).all()
    return [{"id": x.id, "level": x.level, "event_type": x.event_type, "message": x.message, "entity_type": x.entity_type, "entity_id": x.entity_id, "created_at": x.created_at} for x in rows]

@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    def value(key: str, default: str) -> str:
        row = db.get(Setting, key); return row.value if row and row.value else default
    return {
        "auto_send_reminders": value("auto_send_reminders", "true" if settings.auto_send_reminders else "false") == "true",
        "auto_reply_enabled": value("auto_reply_enabled", "false") == "true",
        "google_configured": bool(settings.google_service_account_file), "google_default_sheet_id": settings.google_default_sheet_id,
        "reminder_hours_before": settings.reminder_hours_before,
        "min_send_interval_ms": int(value("min_send_interval_ms", "12000")),
        "reminder_first_hours_before": int(value("reminder_first_hours_before", "24")),
        "reminder_second_hours_before": int(value("reminder_second_hours_before", "2")),
        "overdue_reminder_hours_after": int(value("overdue_reminder_hours_after", "23")),
    }

@router.patch("/settings")
def patch_settings(payload: dict, db: Session = Depends(get_db)):
    allowed = {
        "auto_send_reminders": ("auto_send_reminders", lambda v: "true" if bool(v) else "false"),
        "min_send_interval_ms": ("min_send_interval_ms", lambda v: str(max(5000, min(int(v), 3600000)))),
        "reminder_first_hours_before": ("reminder_first_hours_before", lambda v: str(max(1, min(int(v), 24)))),
        "reminder_second_hours_before": ("reminder_second_hours_before", lambda v: str(max(1, min(int(v), 23)))),
        "overdue_reminder_hours_after": ("overdue_reminder_hours_after", lambda v: str(max(1, min(int(v), 23)))),
    }
    for field, (key, convert) in allowed.items():
        if field not in payload: continue
        try: normalized = convert(payload[field])
        except (TypeError, ValueError): raise HTTPException(400, f"Giá trị {field} không hợp lệ")
        row = db.get(Setting, key) or Setting(key=key); row.value = normalized; db.add(row)
    first_row = db.get(Setting, "reminder_first_hours_before")
    second_row = db.get(Setting, "reminder_second_hours_before")
    if first_row and second_row and int(second_row.value) >= int(first_row.value):
        db.rollback()
        raise HTTPException(400, "Mốc nhắc lần 2 phải nhỏ hơn mốc nhắc lần 1.")
    db.commit()
    log(db, "settings.updated", "Đã cập nhật cấu hình tốc độ gửi và lịch nhắc nhiệm vụ.")
    db.commit()
    return get_settings(db)

@router.post("/auto-replies/import/preview")
async def preview_auto_reply_import(file: UploadFile = File(...)):
    """Read a CSV/XLSX file and return preview rules without saving settings."""
    filename = Path(file.filename or "").name
    extension = Path(filename).suffix.lower()

    if extension not in {".csv", ".xlsx"}:
        await file.close()
        raise HTTPException(
            status_code=400,
            detail="Chỉ hỗ trợ file CSV (.csv) và Excel (.xlsx).",
        )

    try:
        content = await file.read(MAX_IMPORT_FILE_BYTES + 1)
    finally:
        await file.close()

    if len(content) > MAX_IMPORT_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File vượt quá dung lượng tối đa 5 MB.")

    try:
        result = parse_auto_reply_rules_file(filename, content)
    except RuleImportError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    return {
        "filename": filename,
        "format": extension.lstrip("."),
        "rules": result.rules,
        "warnings": result.warnings,
        "summary": {
            "total_data_rows": result.total_data_rows,
            "valid_rules": len(result.rules),
            "warning_count": len(result.warnings),
            "max_rules_per_import": 100,
        },
    }


@router.get("/auto-replies")
def get_auto_replies(db: Session = Depends(get_db)):
    enabled_row = db.get(Setting, "auto_reply_enabled")
    groups_row = db.get(Setting, "auto_reply_group_ids")
    rules_row = db.get(Setting, "auto_reply_rules")
    try:
        group_ids = json.loads(groups_row.value) if groups_row and groups_row.value else []
    except (TypeError, json.JSONDecodeError):
        group_ids = []
    try:
        rules = json.loads(rules_row.value) if rules_row and rules_row.value else []
    except (TypeError, json.JSONDecodeError):
        rules = []
    return {
        "enabled": enabled_row.value == "true" if enabled_row else False,
        "group_ids": group_ids if isinstance(group_ids, list) else [],
        "rules": rules if isinstance(rules, list) else [],
    }


@router.put("/auto-replies")
def update_auto_replies(payload: dict, db: Session = Depends(get_db)):
    enabled = bool(payload.get("enabled", False))
    group_ids = payload.get("group_ids", [])
    rules = payload.get("rules", [])
    if not isinstance(group_ids, list) or not all(isinstance(item, str) for item in group_ids):
        raise HTTPException(400, "Danh sách nhóm được phép không hợp lệ")
    if not isinstance(rules, list) or len(rules) > 100:
        raise HTTPException(400, "Danh sách quy tắc trả lời không hợp lệ")

    normalized_rules = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        title = str(rule.get("title", "")).strip()[:180]
        answer = str(rule.get("answer", "")).strip()[:5000]
        keywords = rule.get("keywords", [])
        if not title or not answer or not isinstance(keywords, list):
            continue
        clean_keywords = list(dict.fromkeys(str(item).strip()[:100] for item in keywords if str(item).strip()))[:30]
        if not clean_keywords:
            continue
        normalized_rules.append({
            "id": str(rule.get("id") or uuid.uuid4()),
            "title": title,
            "keywords": clean_keywords,
            "answer": answer,
            "enabled": bool(rule.get("enabled", True)),
        })

    valid_group_ids = {row.id for row in db.query(Group).filter(Group.is_active == True, Group.account_id.is_not(None)).all()
                       if not row.external_id.startswith("DEMO-")}
    group_ids = list(dict.fromkeys(group_id for group_id in group_ids if group_id in valid_group_ids))

    values = {
        "auto_reply_enabled": "true" if enabled else "false",
        "auto_reply_group_ids": json.dumps(group_ids, ensure_ascii=False),
        "auto_reply_rules": json.dumps(normalized_rules, ensure_ascii=False),
    }
    for key, value in values.items():
        row = db.get(Setting, key) or Setting(key=key)
        row.value = value
        db.add(row)
    log(db, "auto_reply.updated", f"Bot phản hồi seller {'đã bật' if enabled else 'đã tắt'}; {len(group_ids)} nhóm được chọn, {len(normalized_rules)} quy tắc.")
    db.commit()
    return get_auto_replies(db)


@router.post("/integrations/google/sync")
def google_sync(payload: GoogleSyncRequest, db: Session = Depends(get_db)):
    try: rows, headers = sync_sheet_rows(payload.spreadsheet_id, payload.range)
    except Exception as exc: raise HTTPException(400, f"Google Sheets sync failed: {exc}")
    tab = payload.range.split("!")[0] if "!" in payload.range else "Tasks"
    imported = updated = 0
    for index, row in enumerate(rows, start=2):
        title = str(row.get("title") or row.get("task") or row.get("task_name") or "").strip()
        if not title: continue
        sheet_row = index
        item = db.query(Task).filter(Task.source_sheet_id == payload.spreadsheet_id, Task.source_sheet_row == sheet_row, Task.source_sheet_tab == tab).first()
        shop_id = item.shop_id if item else None
        shop_name = str(row.get("shop_name") or row.get("shop") or "").strip()
        if shop_name:
            platform = str(row.get("platform") or "Shopee").strip()
            shop = db.query(Shop).filter(func.lower(Shop.name) == shop_name.lower(), Shop.platform == platform).first()
            if not shop:
                shop = Shop(id=str(uuid.uuid4()), name=shop_name, platform=platform, shop_url=str(row.get("shop_url") or ""), contact_name=str(row.get("contact_name") or ""))
                db.add(shop); db.flush()
            else:
                if row.get("shop_url"): shop.shop_url = str(row["shop_url"])
                if row.get("contact_name"): shop.contact_name = str(row["contact_name"])
            shop_id = shop.id
        external_group_id = str(row.get("group_id") or row.get("zalo_group_id") or "").strip()
        mapped_group = db.query(Group).filter(Group.external_id == external_group_id).first() if external_group_id else None
        cam_text = str(row.get("cam_id") or "").strip()
        mapped_cam = db.get(CAM, cam_text) if cam_text else None
        deadline = None
        raw_deadline = str(row.get("deadline") or row.get("due_date") or "").strip()
        if raw_deadline:
            try: deadline = datetime.fromisoformat(raw_deadline.replace("Z", "+00:00"))
            except ValueError: pass
        if item:
            item.title = title; item.description = str(row.get("description") or row.get("notes") or item.description)
            if shop_id: item.shop_id = shop_id
            if mapped_group: item.group_id = mapped_group.id; item.account_id = mapped_group.account_id; item.cam_id = mapped_group.cam_id
            elif mapped_cam: item.cam_id = mapped_cam.id
            if row.get("status"): item.status = str(row["status"]).strip().lower().replace(" ", "_") if str(row["status"]).strip().lower().replace(" ", "_") in ALLOWED_TASK_STATES else item.status
            if deadline: item.deadline = deadline
            updated += 1
        else:
            item = Task(id=str(uuid.uuid4()), title=title, task_type=str(row.get("task_type") or "general"),
                        description=str(row.get("description") or row.get("notes") or ""), status="new", priority=str(row.get("priority") or "normal"),
                        shop_id=shop_id, group_id=mapped_group.id if mapped_group else None,
                        cam_id=mapped_group.cam_id if mapped_group else (mapped_cam.id if mapped_cam else None),
                        account_id=mapped_group.account_id if mapped_group else None,
                        source_sheet_id=payload.spreadsheet_id, source_sheet_row=sheet_row, source_sheet_tab=tab,
                        drive_folder_id=str(row.get("drive_folder_id") or settings.google_default_drive_folder_id), deadline=deadline,
                        details={"sheet_row": row})
            db.add(item); imported += 1
    log(db, "sheets.synced", f"Google Sheets sync: nhập mới {imported}, cập nhật {updated} task.")
    db.commit()
    return {"imported": imported, "updated": updated, "rows": len(rows), "columns": headers}


@router.post("/s2s/preview")
async def s2s_preview(sheet_url: str = Form(""), file: UploadFile | None = File(None), db: Session = Depends(get_db)):
    """Read the S2S sheet (public Google Sheets link or uploaded CSV/XLSX), group Uncompetitive SKUs by shop."""
    try:
        if file is not None and file.filename:
            table = read_table(file.filename, await file.read(MAX_IMPORT_FILE_BYTES + 1))
        elif sheet_url.strip() and (robot := service_account_email()):
            sheet_ref(sheet_url)  # reject non-Google links before calling the API
            try:
                table = await run_in_threadpool(read_sheet, sheet_url)
            except S2SError:
                raise
            except Exception as error:  # googleapiclient HttpError, network
                raise S2SError(f"Không đọc được Sheet: chia sẻ Sheet quyền Người chỉnh sửa cho {robot}. ({str(error)[:160]})") from error
        elif sheet_url.strip():
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                response = await client.get(google_csv_url(sheet_url))
            if response.status_code != 200:
                raise S2SError("Không tải được Sheet: hãy chia sẻ ở chế độ 'Bất kỳ ai có đường liên kết đều xem được', hoặc tải file lên.")
            table = read_table("sheet.csv", response.content)
        else:
            raise S2SError("Dán link Google Sheet hoặc chọn file CSV/XLSX.")
        shops, warnings, total = find_uncompetitive(table)
    except S2SError as error:
        raise HTTPException(400, str(error)) from error
    except httpx.RequestError as error:
        raise HTTPException(502, f"Không kết nối được Google Sheets: {error}") from error
    finally:
        if file is not None: await file.close()
    # Suggest the target group: a registered shop with that name, else a Zalo group with that name.
    groups = db.query(Group).filter(Group.is_active == True, Group.is_lead_source == False).all()
    by_group_name = {g.name.casefold(): g.id for g in groups}
    active_ids = {g.id for g in groups}
    for entry in shops:
        key = entry["shop"].casefold()
        shop = db.query(Shop).filter(func.lower(Shop.name) == key).first()
        entry["group_id"] = shop.group_id if shop and shop.group_id in active_ids else by_group_name.get(key)
    return {"shops": shops, "warnings": warnings, "total_rows": total,
            "uncompetitive": sum(len(s["items"]) for s in shops), "service_account": service_account_email()}


@router.post("/s2s/tasks")
def s2s_create_tasks(payload: S2SCreate, db: Session = Depends(get_db)):
    """One S2S task per shop; reuses the task engine (queue, schedule, reminders, evidence)."""
    created, failed = [], []
    try: sheet_ref(payload.source); from_google = True
    except S2SError: from_google = False  # uploaded file: nothing to write back
    for entry in payload.shops:
        details = {"s2s_shop": entry.shop, "s2s_items": [item.model_dump() for item in entry.items],
                   "s2s_source": payload.source, "deadline_text": _local_time_text(payload.deadline)}
        if from_google and entry.status_col is not None:
            details["s2s_sheet"] = {"url": payload.source, "status_col": entry.status_col, "item_col": entry.item_col}
        task_payload = TaskCreate(
            title=f"S2S chỉnh giá - {entry.shop}", task_type="s2s_pricing", distribution_type="specific",
            group_ids=[entry.group_id], deadline=payload.deadline, priority="high",
            description=f"{len(entry.items)} SKU Uncompetitive cần chỉnh giá Shopee ≤ TikTok.",
            message_count=payload.message_count, message_interval_seconds=payload.message_interval_seconds,
            details=details,
        )
        try:
            created.append(create_task(task_payload, db))
        except HTTPException as error:
            db.rollback()
            failed.append({"shop": entry.shop, "error": error.detail})
    return {"created": created, "failed": failed}


def _local_time_text(value: datetime) -> str:
    value = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return value.astimezone(ZoneInfo(settings.timezone)).strftime("%d/%m/%Y %H:%M")


# The following routes are private to the local Node gateway. Keep gateway bound to loopback.
@router.post("/internal/gateway/reset")
def gateway_reset(x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    _require_gateway(x_gateway_key)
    rows = db.query(Account).filter(Account.status.in_(["connected", "connecting"])).all()
    for item in rows:
        item.status = "disconnected"
        item.last_error = "Gateway process restarted; scan QR again to create a new in-memory session."
    if rows:
        log(db, "zalo.gateway_restarted", f"Gateway restarted; marked {len(rows)} account(s) disconnected.", "warning")
    db.commit()
    return {"disconnected": len(rows)}

@router.post("/internal/accounts/{account_id}/status")
def gateway_account_status(account_id: str, payload: GatewayAccountStatus, x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    _require_gateway(x_gateway_key)
    item = db.get(Account, account_id)
    if not item: raise HTTPException(404, "Account not found")
    item.status = payload.status
    item.zca_user_id = payload.zca_user_id or item.zca_user_id
    item.zalo_display_name = payload.display_name or item.zalo_display_name
    item.last_error = payload.error
    if payload.status == "connected": item.last_connected_at = datetime.now(timezone.utc)
    log(db, "zalo.account_status", f"{item.name}: {payload.status}" + (f" — {payload.error}" if payload.error else ""), "warning" if payload.status == "error" else "info", "account", item.id)
    db.commit(); return {"ok": True}

def _escalate_to_kam(db: Session, group: Group, convo: Conversation, payload: InboundEvent):
    kam = db.get(CAM, group.cam_id) if group.cam_id else None
    log(db, "auto_reply.escalated",
        f"Cần {kam.name if kam else 'KAM'} trả lời trong nhóm {group.name}: \"{payload.content[:200]}\" ({payload.sender_name or 'Shop'})",
        "warning", "conversation", convo.id)


@router.post("/internal/events/message")
def gateway_message(payload: InboundEvent, x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    _require_gateway(x_gateway_key)
    if payload.is_self: return {"ok": True, "ignored": True}
    if payload.external_message_id:
        duplicate = db.query(Message).filter(Message.account_id == payload.account_id, Message.external_message_id == payload.external_message_id).first()
        if duplicate: return {"ok": True, "duplicate": True}
    account = db.get(Account, payload.account_id)
    if not account: raise HTTPException(404, "Account not found")
    group = db.query(Group).filter(Group.external_id == payload.thread_id).first() if payload.thread_type == "group" else None
    if not group or not group.is_active:
        # Private chats and groups the tool does not manage: every feature works in active
        # groups only, so store nothing (the account is often a personal Zalo).
        return {"ok": True, "ignored": True}
    convo = db.query(Conversation).filter(Conversation.account_id == payload.account_id, Conversation.external_thread_id == payload.thread_id).first()
    now = datetime.now(timezone.utc)
    effective_message_id = payload.external_message_id or f"local-in-{uuid.uuid4()}"
    if not convo:
        convo = Conversation(id=str(uuid.uuid4()), account_id=payload.account_id, group_id=group.id if group else None,
                             external_thread_id=payload.thread_id, thread_type=payload.thread_type, title=group.name if group else payload.sender_name or "Zalo conversation")
        db.add(convo); db.flush()
    convo.last_message = payload.content; convo.last_message_at = now; convo.unread_count += 1
    msg = Message(id=str(uuid.uuid4()), conversation_id=convo.id, account_id=payload.account_id, external_message_id=effective_message_id,
                  sender_name=payload.sender_name or "Shop", content=payload.content, is_outbound=False, delivery_state="received", created_at=now)
    db.add(msg)
    log(db, "zalo.message_received", f"Tin nhắn mới từ {convo.title}: {payload.content[:140]}", entity_type="conversation", entity_id=convo.id)
    if group and group.is_lead_source and group.account_id == payload.account_id:
        existing_intake = db.query(TaskIntake).filter(TaskIntake.account_id == payload.account_id, TaskIntake.external_message_id == effective_message_id).first()
        if not existing_intake:
            suggestions = classify_lead_message(payload.content, payload.sender_name)
            # Strong exact-name filter: only infer a shop when its registered name appears
            # as a complete phrase in the message; avoid speculative fuzzy assignment.
            normalized_message = re.sub(r"\s+", " ", payload.content.casefold())
            known_shops = db.query(Shop).order_by(Shop.name.desc()).all()
            matches = [shop for shop in known_shops if len(shop.name.strip()) >= 3 and shop.name.casefold() in normalized_message]
            if len(matches) == 1:
                suggestions["suggested_shop_name"] = matches[0].name
                suggestions["suggested_platform"] = suggestions.get("suggested_platform") or matches[0].platform
            intake = TaskIntake(id=str(uuid.uuid4()), account_id=payload.account_id, group_id=group.id,
                                external_message_id=effective_message_id, sender_name=payload.sender_name or "Lead",
                                content=payload.content, **suggestions)
            db.add(intake)
            log(db, "lead_intake.created", f"Đã nhận yêu cầu mới từ nhóm Lead {group.name}; chờ phân loại và phân công CAM.",
                entity_type="lead_intake", entity_id=intake.id)
    # Conservative deterministic cue: a shop saying it has fixed the issue moves the latest open task to human verification, never auto-completes it.
    cue = payload.content.lower()
    done_cues = ["đã sửa", "đã cập nhật", "đã fix", "đã hoàn thành", "xong rồi", "done"]
    if group and group.account_id == payload.account_id and any(word in cue for word in done_cues):
        task = db.query(Task).filter(Task.group_id == group.id, Task.status.in_(["waiting_shop", "in_progress", "needs_check"])).order_by(desc(Task.created_at)).first()
        if task:
            task.status = "needs_check"
            log(db, "task.shop_replied", f"Shop có vẻ đã xử lý task '{task.title}'. Chuyển sang cần người kiểm tra.", entity_type="task", entity_id=task.id)

    # Seller reply bot: respond only in explicitly selected, real, mapped groups.
    # A keyword rule supplies a pre-approved answer first. If none matches and an LLM key
    # is configured, the AI answers strictly from the same rules (the FAQ) or escalates to the KAM.
    auto_enabled = db.get(Setting, "auto_reply_enabled")
    allowed_groups_row = db.get(Setting, "auto_reply_group_ids")
    rules_row = db.get(Setting, "auto_reply_rules")
    if (payload.thread_type == "group" and group and group.is_active and not group.is_lead_source
            and group.account_id == payload.account_id and not group.external_id.startswith("DEMO-")
            and payload.sender_id and auto_enabled and auto_enabled.value == "true"):
        try:
            allowed_group_ids = json.loads(allowed_groups_row.value) if allowed_groups_row and allowed_groups_row.value else []
            reply_rules = json.loads(rules_row.value) if rules_row and rules_row.value else []
        except (TypeError, json.JSONDecodeError):
            allowed_group_ids, reply_rules = [], []
        if group.id in allowed_group_ids:
            reply_rules = reply_rules if isinstance(reply_rules, list) else []
            matched_rule = select_reply_rule(payload.content, reply_rules)
            answer_text, answer_source = "", ""
            if matched_rule:
                answer_text = str(matched_rule["answer"]).strip()
                answer_source = f"quy tắc '{matched_rule.get('title', 'Phản hồi seller')}'"
            elif ai_enabled():
                try:
                    ai_result = ai_answer(payload.content, reply_rules)
                except anthropic.APIError as exc:
                    ai_result = ESCALATE
                    log(db, "auto_reply.ai_error", f"AI lỗi ({type(exc).__name__}); chuyển KAM xử lý.", "warning", "conversation", convo.id)
                if ai_result == ESCALATE:
                    _escalate_to_kam(db, group, convo, payload)
                elif ai_result != SKIP:
                    answer_text, answer_source = ai_result, "AI theo FAQ"
            elif "?" in payload.content:
                # No AI configured: still tell the KAM about unanswered questions.
                _escalate_to_kam(db, group, convo, payload)
            if answer_text:
                seller_label = "@" + (payload.sender_name or "Shop").replace("\n", " ").strip()[:70]
                reply_content = f"{seller_label} {answer_text}"
                mention_length = len(seller_label.encode("utf-16-le")) // 2
                auto_item = Outbox(
                    id=str(uuid.uuid4()), request_id=str(uuid.uuid4()), account_id=payload.account_id,
                    thread_id=payload.thread_id, thread_type="group", content=reply_content,
                    mentions=[{"uid": payload.sender_id, "pos": 0, "len": mention_length}],
                    state="approved",
                )
                db.add(auto_item)
                log(db, "auto_reply.queued", f"Đã trả lời bằng {answer_source} và đưa vào hàng gửi.",
                    entity_type="outbox", entity_id=auto_item.id)
    db.commit(); return {"ok": True, "conversation_id": convo.id}

@router.get("/internal/outbox/claim")
def gateway_claim_outbox(account_id: str, x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    _require_gateway(x_gateway_key)
    account = db.get(Account, account_id)
    if not account or account.status != "connected":
        return {"item": None}

    min_interval = max(5000, int((db.get(Setting, "min_send_interval_ms").value if db.get(Setting, "min_send_interval_ms") else "12000") or "12000"))
    last_sent = db.get(Setting, "global_last_send_at")
    if last_sent and last_sent.value:
        try:
            last_dt = datetime.fromisoformat(last_sent.value)
            if last_dt.tzinfo is None: last_dt = last_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - last_dt < timedelta(milliseconds=min_interval): return {"item": None}
        except ValueError: pass
    candidates = db.query(Outbox).filter(
        Outbox.account_id == account_id, Outbox.state == "approved"
    ).order_by(Outbox.created_at).limit(50).all()

    for item in candidates:
        if item.task_id:
            linked_task = db.get(Task, item.task_id)
            if not linked_task or linked_task.status in {"completed", "cancelled", "failed"}:
                item.state = "cancelled"
                item.last_error = "Nhiệm vụ đã kết thúc/hủy; gateway đã chặn gửi."
                continue
            if linked_task.deadline and (item.purpose in {"task_initial", "reminder_due_first", "reminder_due_second"} or item.purpose.startswith("task_repeat_")):
                linked_deadline = linked_task.deadline if linked_task.deadline.tzinfo else linked_task.deadline.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) >= linked_deadline:
                    item.state = "cancelled"
                    item.last_error = "Tin nhắn yêu cầu/nhắc trước hạn đã hết hiệu lực sau deadline."
                    continue
            if _cancel_expired_task(db, linked_task):
                item.state = "cancelled"
                item.last_error = "Nhiệm vụ đã tự động hủy sau 24 giờ quá deadline."
                continue

        if item.thread_type == "group":
            mapped_group = db.query(Group).filter(
                Group.external_id == item.thread_id,
                Group.account_id == account_id,
                Group.is_active == True
            ).first()
            if not mapped_group or item.thread_id.startswith("DEMO-"):
                item.state = "failed"
                item.last_error = "Gateway safety check blocked this send: destination is not an active real group mapped to this account."
                log(db, "outbox.blocked", f"Chặn gửi Outbox {item.id}: group mapping không hợp lệ.", "warning", "outbox", item.id)
                continue

        item.state = "processing"
        item.attempt_count += 1
        db.commit()
        return {"item": {
            "id": item.id, "request_id": item.request_id, "thread_id": item.thread_id,
            "thread_type": item.thread_type, "content": item.content, "mentions": item.mentions or []
        }}

    db.commit()
    return {"item": None}

@router.post("/internal/outbox/{outbox_id}/validate")
def gateway_validate_outbox(outbox_id: str, x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Final server-side safety check immediately before Gateway calls Zalo."""
    _require_gateway(x_gateway_key)
    item = db.get(Outbox, outbox_id)
    if not item or item.state != "processing": return {"allowed": False, "reason": "Outbox item is no longer processing."}
    if item.task_id:
        task = db.get(Task, item.task_id)
        if not task or task.status in {"completed", "cancelled", "failed"}:
            item.state = "cancelled"; item.last_error = "Nhiệm vụ đã kết thúc trước khi Gateway gửi tin."
            db.commit(); return {"allowed": False, "reason": item.last_error}
        if _cancel_expired_task(db, task):
            item.state = "cancelled"; item.last_error = "Nhiệm vụ đã tự động hủy trước khi Gateway gửi tin."
            db.commit(); return {"allowed": False, "reason": item.last_error}
        if task.deadline and (item.purpose in {"task_initial", "reminder_due_first", "reminder_due_second"} or item.purpose.startswith("task_repeat_")):
            deadline = task.deadline if task.deadline.tzinfo else task.deadline.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= deadline:
                item.state = "cancelled"; item.last_error = "Tin nhắn trước hạn đã hết hiệu lực."
                db.commit(); return {"allowed": False, "reason": item.last_error}
    return {"allowed": True}


@router.post("/internal/outbox/{outbox_id}/result")
def gateway_outbox_result(outbox_id: str, payload: GatewayResult, x_gateway_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    _require_gateway(x_gateway_key)
    item = db.get(Outbox, outbox_id)
    if not item: raise HTTPException(404, "Outbox not found")
    if payload.state not in {"sent", "failed", "unknown"}: raise HTTPException(400, "Invalid result state")
    item.state = payload.state; item.last_error = payload.error; item.processed_at = datetime.now(timezone.utc)
    global_last = db.get(Setting, "global_last_send_at") or Setting(key="global_last_send_at")
    global_last.value = item.processed_at.isoformat(); db.add(global_last)
    if payload.state == "sent":
        if item.task_id:
            related_task = db.get(Task, item.task_id)
            if related_task and related_task.status in {"queued", "in_progress"}:
                related_task.status = "waiting_shop"
        convo = db.query(Conversation).filter(Conversation.account_id == item.account_id, Conversation.external_thread_id == item.thread_id).first()
        if not convo:
            group = db.query(Group).filter(Group.external_id == item.thread_id).first()
            convo = Conversation(id=str(uuid.uuid4()), account_id=item.account_id, group_id=group.id if group else None, external_thread_id=item.thread_id, thread_type=item.thread_type, title=group.name if group else "Zalo conversation")
            db.add(convo); db.flush()
        convo.last_message = item.content; convo.last_message_at = item.processed_at
        db.add(Message(id=str(uuid.uuid4()), conversation_id=convo.id, account_id=item.account_id, external_message_id=payload.external_message_id or f"local-out-{uuid.uuid4()}",
                       sender_name="Bạn", content=item.content, is_outbound=True, delivery_state="sent", created_at=item.processed_at))
    log(db, f"outbox.{payload.state}", f"Tin nhắn {item.id}: {payload.state}" + (f" — {payload.error}" if payload.error else ""), "warning" if payload.state != "sent" else "info", "outbox", item.id)
    db.commit(); return {"ok": True}
