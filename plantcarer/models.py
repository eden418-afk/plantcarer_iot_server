from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from plantcarer.db import Base
from plantcarer.utils import utcnow


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    zone: Mapped[str | None] = mapped_column(String(128))
    cluster: Mapped[str | None] = mapped_column(String(128))
    location: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="online")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    battery_pct: Mapped[float | None] = mapped_column(Float)
    firmware_version: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    config: Mapped["DeviceConfig | None"] = relationship(
        back_populates="device", uselist=False, cascade="all, delete-orphan"
    )
    telemetry_entries: Mapped[list["Telemetry"]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )
    alerts: Mapped[list["Alert"]] = relationship(back_populates="device", cascade="all, delete-orphan")
    events: Mapped[list["Event"]] = relationship(back_populates="device", cascade="all, delete-orphan")


class DeviceConfig(Base):
    __tablename__ = "device_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), unique=True, nullable=False)
    humidity_threshold: Mapped[float] = mapped_column(Float, default=30.0)
    light_threshold: Mapped[float] = mapped_column(Float, default=20.0)
    irrigation_on_ms: Mapped[int] = mapped_column(Integer, default=3000)
    irrigation_wait_ms: Mapped[int] = mapped_column(Integer, default=5000)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    pending_apply: Mapped[bool] = mapped_column(Boolean, default=False)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_applied_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_applied_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_apply_result: Mapped[str | None] = mapped_column(String(32))
    last_apply_message: Mapped[str | None] = mapped_column(Text)
    desired_state_json: Mapped[dict | None] = mapped_column(JSON)

    device: Mapped[Device] = relationship(back_populates="config")


class Telemetry(Base):
    __tablename__ = "telemetry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False, index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    soil_humidity_pct: Mapped[float] = mapped_column(Float, nullable=False)
    light_level_pct: Mapped[float] = mapped_column(Float, nullable=False)
    light_level_lux: Mapped[float | None] = mapped_column(Float)
    temperature_c: Mapped[float] = mapped_column(Float, nullable=False)
    relay_on: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    led_on: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    water_level_pct: Mapped[float | None] = mapped_column(Float)
    raw_payload_json: Mapped[dict | None] = mapped_column(JSON)

    device: Mapped[Device] = relationship(back_populates="telemetry_entries")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    metadata_json: Mapped[dict | None] = mapped_column(JSON)

    device: Mapped[Device] = relationship(back_populates="alerts")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(32))
    payload_json: Mapped[dict | None] = mapped_column(JSON)

    device: Mapped[Device] = relationship(back_populates="events")
