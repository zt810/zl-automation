from datetime import datetime, timezone
from sqlalchemy import String, Text, Boolean, DateTime, ForeignKey, Integer, UniqueConstraint, JSON, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base

def utcnow():
    return datetime.now(timezone.utc)

class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(30), default="disconnected")
    zca_user_id: Mapped[str] = mapped_column(String(100), default="")
    zalo_display_name: Mapped[str] = mapped_column(String(180), default="")
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    cams: Mapped[list["CAM"]] = relationship(back_populates="account")

class CAM(Base):
    __tablename__ = "cams"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    max_groups: Mapped[int] = mapped_column(Integer, default=50)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    account: Mapped[Account | None] = relationship(back_populates="cams")

class Group(Base):
    __tablename__ = "groups"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(180))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    cam_id: Mapped[str | None] = mapped_column(ForeignKey("cams.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_lead_source: Mapped[bool] = mapped_column(Boolean, default=False)
    member_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(180))
    platform: Mapped[str] = mapped_column(String(40), default="Shopee")
    shop_url: Mapped[str] = mapped_column(Text, default="")
    owner_zalo_url: Mapped[str] = mapped_column(Text, default="")
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"), nullable=True)
    cam_id: Mapped[str | None] = mapped_column(ForeignKey("cams.id"), nullable=True)
    contact_name: Mapped[str] = mapped_column(String(120), default="")
    notes: Mapped[str] = mapped_column(Text, default="")

class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(240))
    task_type: Mapped[str] = mapped_column(String(80), default="general")
    description: Mapped[str] = mapped_column(Text, default="")
    shop_id: Mapped[str | None] = mapped_column(ForeignKey("shops.id"), nullable=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"), nullable=True)
    cam_id: Mapped[str | None] = mapped_column(ForeignKey("cams.id"), nullable=True)
    account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="new", index=True)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    source_sheet_id: Mapped[str] = mapped_column(String(180), default="")
    source_sheet_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_sheet_tab: Mapped[str] = mapped_column(String(120), default="")
    drive_folder_id: Mapped[str] = mapped_column(String(180), default="")
    evidence_path: Mapped[str] = mapped_column(Text, default="")
    evidence_drive_url: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    __table_args__ = (Index("ix_tasks_cam_status", "cam_id", "status"),)


class TaskIntake(Base):
    __tablename__ = "task_intakes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"), nullable=True)
    external_message_id: Mapped[str] = mapped_column(String(180), default="")
    sender_name: Mapped[str] = mapped_column(String(180), default="")
    content: Mapped[str] = mapped_column(Text)
    suggested_title: Mapped[str] = mapped_column(String(240), default="")
    suggested_task_type: Mapped[str] = mapped_column(String(80), default="general")
    suggested_priority: Mapped[str] = mapped_column(String(20), default="normal")
    suggested_shop_name: Mapped[str] = mapped_column(String(180), default="")
    suggested_platform: Mapped[str] = mapped_column(String(40), default="")
    suggested_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    created_task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("account_id", "external_message_id", name="uq_task_intake_account_message"),)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"), nullable=True)
    external_thread_id: Mapped[str] = mapped_column(String(120))
    thread_type: Mapped[str] = mapped_column(String(16), default="group")
    title: Mapped[str] = mapped_column(String(180), default="Zalo conversation")
    last_message: Mapped[str] = mapped_column(Text, default="")
    last_message_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    unread_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="open")
    __table_args__ = (UniqueConstraint("account_id", "external_thread_id", name="uq_conversation_account_thread"),)

class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    external_message_id: Mapped[str] = mapped_column(String(180), default="")
    sender_name: Mapped[str] = mapped_column(String(180), default="")
    content: Mapped[str] = mapped_column(Text)
    is_outbound: Mapped[bool] = mapped_column(Boolean, default=False)
    delivery_state: Mapped[str] = mapped_column(String(24), default="received")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (UniqueConstraint("account_id", "external_message_id", name="uq_message_account_external"),)

class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), unique=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    thread_id: Mapped[str] = mapped_column(String(120))
    thread_type: Mapped[str] = mapped_column(String(16), default="group")
    content: Mapped[str] = mapped_column(Text)
    mentions: Mapped[list[dict] | None] = mapped_column(JSON, default=list)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    purpose: Mapped[str] = mapped_column(String(40), default="task")
    state: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class ActivityLog(Base):
    __tablename__ = "activity_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    event_type: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str] = mapped_column(String(40), default="")
    entity_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")

