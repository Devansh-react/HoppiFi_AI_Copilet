from datetime import datetime, date
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def uuid() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class MembershipStatus(StrEnum):
    active = "active"
    expired = "expired"
    cancelled = "cancelled"
    paused = "paused"


class BookingStatus(StrEnum):
    confirmed = "confirmed"
    cancelled = "cancelled"
    completed = "completed"


class AttendanceStatus(StrEnum):
    present = "present"
    absent = "absent"


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Membership(Base):
    __tablename__ = "memberships"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    sport: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(32), default=MembershipStatus.active.value)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    venue_id: Mapped[str | None] = mapped_column(String, index=True)
    sport: Mapped[str | None] = mapped_column(String(80), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default=BookingStatus.confirmed.value)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)


class Attendance(Base):
    __tablename__ = "attendance"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    booking_id: Mapped[str | None] = mapped_column(ForeignKey("bookings.id"))
    venue_id: Mapped[str | None] = mapped_column(String, index=True)
    sport: Mapped[str | None] = mapped_column(String(80), index=True)
    attendance_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(32), default=AttendanceStatus.present.value)


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    venue_id: Mapped[str | None] = mapped_column(String, index=True)
    sport: Mapped[str | None] = mapped_column(String(80), index=True)
    payment_method: Mapped[str] = mapped_column(String(80))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class VendorPreference(Base):
    __tablename__ = "vendor_preferences"

    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), primary_key=True)
    default_sport: Mapped[str | None] = mapped_column(String(80))
    default_venue_id: Mapped[str | None] = mapped_column(String)
    preferred_notification_channels: Mapped[dict] = mapped_column(JSONB, default=dict)
    query_history: Mapped[list] = mapped_column(JSONB, default=list)
    report_templates: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=uuid)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    vendor_id: Mapped[str] = mapped_column(String, index=True)
    role: Mapped[str] = mapped_column(String(32))
    operation_type: Mapped[str] = mapped_column(String(120), index=True)
    entity_ids: Mapped[dict] = mapped_column(JSONB, default=dict)
    before_values: Mapped[dict | None] = mapped_column(JSONB)
    after_values: Mapped[dict | None] = mapped_column(JSONB)
    execution_plan: Mapped[dict | None] = mapped_column(JSONB)
    approval_decision: Mapped[str | None] = mapped_column(String(32))
    execution_result: Mapped[dict | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)
