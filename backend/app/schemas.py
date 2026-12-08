from datetime import datetime
from pydantic import BaseModel, Field
from typing import Any

class AccountCreate(BaseModel):
    name: str
    label: str = ""

class CamPatch(BaseModel):
    account_id: str | None = None
    max_groups: int | None = Field(default=None, ge=1, le=100)

class LeadIntakeConvert(BaseModel):
    title: str
    task_type: str = "general"
    description: str = ""
    priority: str = "normal"
    shop_id: str | None = None
    group_id: str | None = None
    cam_id: str | None = None
    account_id: str | None = None
    deadline: datetime | None = None
    drive_folder_id: str = ""
    send_mode: str = "immediate"
    send_at: datetime | None = None

class ShopCreate(BaseModel):
    name: str
    platform: str = "Shopee"
    shop_url: str = ""
    owner_zalo_url: str = ""
    group_id: str | None = None
    cam_id: str | None = None
    contact_name: str = ""
    notes: str = ""

class TaskCreate(BaseModel):
    title: str
    task_type: str = "general"
    description: str = ""
    shop_id: str | None = None
    group_id: str | None = None
    cam_id: str | None = None
    # New multi-recipient task distribution. Legacy group_id/cam_id remain
    # supported for older clients and lead-intake conversion.
    distribution_type: str = "specific"
    group_ids: list[str] = Field(default_factory=list)
    cam_ids: list[str] = Field(default_factory=list)
    priority: str = "normal"
    deadline: datetime | None = None
    drive_folder_id: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    send_mode: str = "immediate"
    send_at: datetime | None = None
    message_count: int = Field(default=1, ge=1, le=10000)
    message_interval_seconds: int = Field(default=86400, ge=5, le=2592000)

class TaskPatch(BaseModel):
    status: str | None = None
    priority: str | None = None
    cam_id: str | None = None
    account_id: str | None = None
    group_id: str | None = None
    deadline: datetime | None = None
    description: str | None = None
    details: dict[str, Any] | None = None

class OutboxCreate(BaseModel):
    account_id: str
    thread_id: str
    thread_type: str = "group"
    content: str
    task_id: str | None = None
    mentions: list[dict[str, Any]] = Field(default_factory=list)

class InboundEvent(BaseModel):
    account_id: str
    thread_id: str
    external_message_id: str = ""
    sender_name: str = ""
    sender_id: str = ""
    content: str
    is_self: bool = False
    thread_type: str = "group"

class GatewayAccountStatus(BaseModel):
    status: str
    zca_user_id: str = ""
    display_name: str = ""
    error: str = ""

class GatewayResult(BaseModel):
    state: str
    error: str = ""
    external_message_id: str = ""

class GoogleSyncRequest(BaseModel):
    spreadsheet_id: str
    range: str = "Tasks!A1:Z"


class S2SItem(BaseModel):
    item: str = Field(default="", max_length=200)
    model: str = Field(default="", max_length=120)
    shp_price: int | None = None
    tts_price: int | None = None
    row: int | None = None

class S2SShop(BaseModel):
    shop: str = Field(max_length=180)
    group_id: str
    items: list[S2SItem] = Field(min_length=1, max_length=500)
    status_col: int | None = None
    item_col: int | None = None

class S2SCreate(BaseModel):
    shops: list[S2SShop] = Field(min_length=1, max_length=300)
    deadline: datetime
    message_count: int = Field(default=1, ge=1, le=10000)
    message_interval_seconds: int = Field(default=86400, ge=5, le=2592000)
    source: str = Field(default="", max_length=500)
