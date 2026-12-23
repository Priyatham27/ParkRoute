"""SQLAlchemy persistence layer and versioned migrations for ParkRoute 2.0 fleet operations."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    inspect,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .operations import db as default_db

IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_DEPOT_NAME = "Rushikonda Central Depot"
DEFAULT_DEPOT_LAT = 17.7812
DEFAULT_DEPOT_LNG = 83.3759
DEFAULT_EARNING_RATE_PAISE = 4000  # ₹40.00 per completed delivery stop

DRIVER_COLORS = [
    "#2563EB",  # Blue
    "#059669",  # Green
    "#EA580C",  # Orange
    "#7C3AED",  # Purple
    "#DB2777",  # Pink
]


class Base(DeclarativeBase):
    pass


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(255))
    applied_at: Mapped[float] = mapped_column(Float)


class DemoArchive(Base):
    """Registry details at reset. Dispatch records and earnings stay in their original tables."""
    __tablename__ = "fleet_demo_archives"

    dispatch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    reset_at: Mapped[float] = mapped_column(Float, index=True)
    registry_json: Mapped[str] = mapped_column(Text)


class FleetSettings(Base):
    __tablename__ = "fleet_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    earning_rate_paise: Mapped[int] = mapped_column(Integer, default=DEFAULT_EARNING_RATE_PAISE)
    depot_name: Mapped[str] = mapped_column(String(100), default=DEFAULT_DEPOT_NAME)
    depot_lat: Mapped[float] = mapped_column(Float, default=DEFAULT_DEPOT_LAT)
    depot_lng: Mapped[float] = mapped_column(Float, default=DEFAULT_DEPOT_LNG)
    default_strategy: Mapped[str] = mapped_column(String(24), default="BALANCED")
    max_stops_per_dispatch: Mapped[int] = mapped_column(Integer, default=20)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class FleetVehicle(Base):
    __tablename__ = "fleet_vehicles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    vehicle_type: Mapped[str] = mapped_column(String(48), default="Electric Cargo Van")
    payload_kg: Mapped[float] = mapped_column(Float, default=250.0)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class FleetDriver(Base):
    __tablename__ = "fleet_drivers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    vehicle_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_vehicles.id", ondelete="RESTRICT"), unique=True
    )
    carry_kg: Mapped[float] = mapped_column(Float, default=15.0)
    max_packages: Mapped[int] = mapped_column(Integer, default=6)
    max_walk_m: Mapped[int] = mapped_column(Integer, default=800)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    color: Mapped[str] = mapped_column(String(20), default=DRIVER_COLORS[0])
    operational_status: Mapped[str] = mapped_column(String(32), default="READY")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class FleetDispatch(Base):
    __tablename__ = "fleet_dispatches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), default="Fleet Dispatch")
    status: Mapped[str] = mapped_column(String(24), default="DRAFT", index=True)
    strategy: Mapped[str] = mapped_column(String(24), default="BALANCED")
    depot_name: Mapped[str] = mapped_column(String(100), default=DEFAULT_DEPOT_NAME)
    depot_lat: Mapped[float] = mapped_column(Float, default=DEFAULT_DEPOT_LAT)
    depot_lng: Mapped[float] = mapped_column(Float, default=DEFAULT_DEPOT_LNG)
    earning_rate_paise: Mapped[int] = mapped_column(Integer, default=DEFAULT_EARNING_RATE_PAISE)
    optimization_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    route_version: Mapped[int] = mapped_column(Integer, default=1)
    state_version: Mapped[int] = mapped_column(Integer, default=1)
    ops_revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    confirmed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class DriverShift(Base):
    __tablename__ = "driver_shifts"
    __table_args__ = (
        UniqueConstraint("dispatch_id", "driver_id", name="uq_shift_dispatch_driver"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="RESTRICT"), index=True
    )
    vehicle_id: Mapped[str] = mapped_column(String(32))
    phase: Mapped[str] = mapped_column(String(32), default="OFF_SHIFT")
    route_version: Mapped[int] = mapped_column(Integer, default=1)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    ended_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    parked_bay_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    previous_bay_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_visit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    excluded_bays_json: Mapped[str] = mapped_column(Text, default="{}")
    error_message: Mapped[str] = mapped_column(Text, default="")
    dropped_out: Mapped[bool] = mapped_column(Boolean, default=False)
    handoff_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    original_assigned_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class DeliveryOrder(Base):
    __tablename__ = "delivery_orders"
    __table_args__ = (
        UniqueConstraint("dispatch_id", "delivery_id", name="uq_order_dispatch_ref"),
    )

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    delivery_id: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(100), default="")
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    package_count: Mapped[int] = mapped_column(Integer, default=1)
    weight_kg: Mapped[float] = mapped_column(Float, default=1.0)
    service_seconds: Mapped[int] = mapped_column(Integer, default=60)
    instructions: Mapped[str] = mapped_column(String(160), default="")
    priority: Mapped[int] = mapped_column(Integer, default=1)
    deadline_epoch: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", index=True)
    custody_state: Mapped[str] = mapped_column(String(32), default="UNASSIGNED")
    assigned_driver_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    original_driver_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assigned_bay_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    visit_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sequence_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_arrival: Mapped[float | None] = mapped_column(Float, nullable=True)
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    unassigned_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class ParkingBay(Base):
    __tablename__ = "parking_bays"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    access: Mapped[str] = mapped_column(String(200), default="")
    permitted: Mapped[bool] = mapped_column(Boolean, default=True)
    restricted_vehicle: Mapped[str] = mapped_column(String(32), default="")
    opens: Mapped[int] = mapped_column(Integer, default=0)
    closes: Mapped[int] = mapped_column(Integer, default=24)
    max_minutes: Mapped[int] = mapped_column(Integer, default=45)
    search_seconds: Mapped[int] = mapped_column(Integer, default=30)
    failure_seconds: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="AVAILABLE_REPORTED")
    ttl_minutes: Mapped[int] = mapped_column(Integer, default=30)
    observed_at: Mapped[float] = mapped_column(Float, default=time.time)
    reporter: Mapped[str] = mapped_column(String(64), default="Dispatcher")
    busy_lanes: Mapped[int] = mapped_column(Integer, default=0)
    busy_until: Mapped[float] = mapped_column(Float, default=0.0)
    is_fictional_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class ParkingObservation(Base):
    __tablename__ = "parking_observations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    bay_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("parking_bays.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(32))
    reporter: Mapped[str] = mapped_column(String(64))
    ttl_minutes: Mapped[int] = mapped_column(Integer)
    busy_lanes: Mapped[int] = mapped_column(Integer, default=0)
    busy_until: Mapped[float] = mapped_column(Float, default=0.0)
    note: Mapped[str] = mapped_column(String(240), default="")
    observed_at: Mapped[float] = mapped_column(Float, default=time.time)


class ParkingVisit(Base):
    __tablename__ = "parking_visits"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="RESTRICT"), index=True
    )
    vehicle_id: Mapped[str] = mapped_column(String(32))
    bay_id: Mapped[str] = mapped_column(String(32))
    bay_name: Mapped[str] = mapped_column(String(80))
    visit_order: Mapped[int] = mapped_column(Integer, default=0)
    lane_index: Mapped[int] = mapped_column(Integer, default=0)
    stop_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    arrival_time: Mapped[float] = mapped_column(Float)
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    drive_seconds: Mapped[int] = mapped_column(Integer, default=0)
    drive_meters: Mapped[int] = mapped_column(Integer, default=0)
    search_seconds: Mapped[int] = mapped_column(Integer, default=0)
    wait_seconds: Mapped[int] = mapped_column(Integer, default=0)
    walk_seconds: Mapped[int] = mapped_column(Integer, default=0)
    walk_meters: Mapped[int] = mapped_column(Integer, default=0)
    service_seconds: Mapped[int] = mapped_column(Integer, default=0)
    disruption_seconds: Mapped[int] = mapped_column(Integer, default=0)
    total_cost_seconds: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="PLANNED")
    alternative_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    legs_json: Mapped[str] = mapped_column(Text, default="[]")


class ParkingReservation(Base):
    __tablename__ = "parking_reservations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="RESTRICT"), index=True
    )
    vehicle_id: Mapped[str] = mapped_column(String(32))
    bay_id: Mapped[str] = mapped_column(String(32), index=True)
    visit_id: Mapped[str] = mapped_column(String(64), index=True)
    lane_index: Mapped[int] = mapped_column(Integer, default=0)
    estimated_arrival: Mapped[float] = mapped_column(Float)
    reserved_start: Mapped[float] = mapped_column(Float)
    reserved_end: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(24), default="Reserved", index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    actual_arrival: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_departure: Mapped[float | None] = mapped_column(Float, nullable=True)
    overrun_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)


class DriverSession(Base):
    __tablename__ = "driver_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="CASCADE"), index=True
    )
    vehicle_id: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[float] = mapped_column(Float)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_contact_at: Mapped[float] = mapped_column(Float, default=time.time)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class PairingInvitation(Base):
    __tablename__ = "pairing_invitations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), index=True)
    code_hash: Mapped[str] = mapped_column(String(128), index=True)
    expires_at: Mapped[float] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class DriverRequestLog(Base):
    __tablename__ = "driver_requests"
    __table_args__ = (
        UniqueConstraint(
            "dispatch_id", "driver_id", "request_id", name="uq_driver_req_idem"
        ),
    )

    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(String(64), index=True)
    driver_id: Mapped[str] = mapped_column(String(32), index=True)
    request_id: Mapped[str] = mapped_column(String(80))
    fingerprint: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class EarningsEntry(Base):
    __tablename__ = "earnings_entries"
    __table_args__ = (
        UniqueConstraint("dispatch_id", "delivery_id", name="uq_earning_dispatch_delivery"),
        Index("ix_earnings_driver_date", "driver_id", "ist_date"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("fleet_dispatches.id", ondelete="CASCADE"), index=True
    )
    delivery_id: Mapped[str] = mapped_column(String(32))
    driver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("fleet_drivers.id", ondelete="RESTRICT"), index=True
    )
    vehicle_id: Mapped[str] = mapped_column(String(32))
    amount_paise: Mapped[int] = mapped_column(Integer)
    rate_paise: Mapped[int] = mapped_column(Integer)
    source_event_id: Mapped[str] = mapped_column(String(64))
    ist_date: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    driver_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    vehicle_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivery_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bay_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), default="activity")
    message: Mapped[str] = mapped_column(String(255))
    note: Mapped[str] = mapped_column(String(255), default="")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)


class OptimizationSummary(Base):
    __tablename__ = "optimization_summaries"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    dispatch_id: Mapped[str] = mapped_column(String(64), index=True)
    strategy: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(64))
    summary_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


def ist_date_str(epoch: float | None = None) -> str:
    ts = time.time() if epoch is None else epoch
    return datetime.fromtimestamp(ts, IST).strftime("%Y-%m-%d")


def make_session_factory(engine=None) -> sessionmaker[Session]:
    target = engine or default_db
    return sessionmaker(bind=target, autoflush=False, expire_on_commit=False)


def init_fleet_db(engine=None) -> None:
    target = engine or default_db
    Base.metadata.create_all(bind=target)
    SessionFactory = make_session_factory(target)
    with SessionFactory() as session:
        with session.begin():
            settings = session.get(FleetSettings, 1)
            if settings is None:
                session.add(FleetSettings(id=1, updated_at=time.time()))
            _apply_migrations(session, target)


def _ensure_v21_columns(session: Session, engine) -> None:
    """Safely add additive v2.1 columns when upgrading an existing v2.0 SQLite database."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "fleet_dispatches" in tables:
        cols = {c["name"] for c in inspector.get_columns("fleet_dispatches")}
        if "ops_revision" not in cols:
            session.execute(
                text("ALTER TABLE fleet_dispatches ADD COLUMN ops_revision INTEGER NOT NULL DEFAULT 1")
            )
    if "delivery_orders" in tables:
        cols = {c["name"] for c in inspector.get_columns("delivery_orders")}
        if "custody_state" not in cols:
            session.execute(
                text(
                    "ALTER TABLE delivery_orders ADD COLUMN custody_state VARCHAR(32) NOT NULL DEFAULT 'UNASSIGNED'"
                )
            )


def _apply_migrations(session: Session, engine) -> None:
    _ensure_v21_columns(session, engine)
    mig_id = "v2_initial_from_live_dispatch"
    if session.get(SchemaMigration, mig_id):
        return
    inspector = inspect(engine)
    if "live_dispatch" in inspector.get_table_names():
        raw = session.execute(
            text("SELECT payload FROM live_dispatch WHERE id=1")
        ).scalar_one_or_none()
        if raw:
            try:
                legacy = json.loads(raw)
                if not isinstance(legacy, dict):
                    raise ValueError("Legacy live_dispatch payload must be a JSON object.")
                _migrate_legacy_live_dispatch(session, legacy)
            except (ValueError, KeyError, TypeError) as exc:
                raise RuntimeError(f"Legacy live_dispatch migration failed: {exc}") from exc
    session.add(
        SchemaMigration(
            version=mig_id,
            description="Initialize v2 fleet tables and migrate compatible single-driver live_dispatch",
            applied_at=time.time(),
        )
    )


def _migrate_legacy_live_dispatch(session: Session, legacy: dict) -> None:
    # Migrate parking bays first regardless of whether an assignment exists.
    now = time.time()
    for bid, b in (legacy.get("bays") or {}).items():
        lat = float(b["latitude"])
        lng = float(b["longitude"])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise ValueError(f"Invalid bay coordinates for {bid}")
        if session.get(ParkingBay, bid) is None:
            session.add(
                ParkingBay(
                    id=bid,
                    name=b.get("name", bid),
                    latitude=lat,
                    longitude=lng,
                    capacity=int(b.get("capacity", 1)),
                    access=b.get("access", ""),
                    permitted=bool(b.get("permitted", True)),
                    restricted_vehicle=b.get("vehicle", ""),
                    opens=int(b.get("opens", 0)),
                    closes=int(b.get("closes", 24)),
                    max_minutes=int(b.get("max_minutes", 30)),
                    search_seconds=int(b.get("search", 30)),
                    failure_seconds=int(b.get("failure", 0)),
                    status=b.get("status", "UNKNOWN"),
                    ttl_minutes=int(b.get("ttl", 15)),
                    observed_at=float(b.get("observed", now)),
                    reporter=b.get("reporter", "Migrated"),
                    busy_lanes=int(b.get("busy_lanes", 0)),
                    busy_until=float(b.get("busy_until", 0.0)),
                    updated_at=now,
                )
            )
    assignment = legacy.get("assignment")
    if not assignment:
        return
    # Avoid duplicating if a dispatch already exists.
    existing = session.query(FleetDispatch).first()
    if existing is not None:
        return
    vehicle_id = assignment["vehicle"]
    if session.get(FleetVehicle, vehicle_id) is None:
        session.add(
            FleetVehicle(
                id=vehicle_id,
                vehicle_type="Migrated Vehicle",
                payload_kg=float(assignment.get("payload", 250)),
                created_at=now,
                updated_at=now,
            )
        )
    driver_id = "DR01"
    if session.get(FleetDriver, driver_id) is None:
        session.add(
            FleetDriver(
                id=driver_id,
                name=f"Driver {vehicle_id}",
                vehicle_id=vehicle_id,
                carry_kg=float(assignment.get("kg", 15)),
                max_packages=int(assignment.get("packages", 6)),
                max_walk_m=int(assignment.get("meters", 800)),
                available=True,
                color=DRIVER_COLORS[0],
                operational_status="ACTIVE" if not legacy.get("ended") else "READY",
                created_at=now,
                updated_at=now,
            )
        )
    dispatch_id = f"migrated-{uuid4().hex[:12]}"
    ended = legacy.get("ended")
    phase = legacy.get("phase", "OFF_SHIFT")
    dispatch_status = (
        "CANCELLED"
        if phase == "CANCELLED"
        else "COMPLETED"
        if ended
        else "ACTIVE"
    )
    settings = session.get(FleetSettings, 1)
    rate = settings.earning_rate_paise if settings else DEFAULT_EARNING_RATE_PAISE
    first_stop = (assignment.get("stops") or [{}])[0]
    depot_lat = float(first_stop.get("latitude", DEFAULT_DEPOT_LAT))
    depot_lng = float(first_stop.get("longitude", DEFAULT_DEPOT_LNG))
    session.add(
        FleetDispatch(
            id=dispatch_id,
            name="Migrated Single-Driver Dispatch",
            status=dispatch_status,
            strategy="BALANCED",
            depot_name="Migrated Origin",
            depot_lat=depot_lat,
            depot_lng=depot_lng,
            earning_rate_paise=rate,
            route_version=int(legacy.get("route_version", 1)),
            state_version=int(legacy.get("state_version", 1)),
            created_at=float(legacy.get("updated", now)),
            confirmed_at=float(legacy.get("updated", now)),
            completed_at=float(ended) if ended else None,
        )
    )
    results = legacy.get("results") or {}
    # Note: Do NOT fabricate retrospective earnings entries for migrated historical deliveries.
    session.add(
        DriverShift(
            id=uuid4().hex,
            dispatch_id=dispatch_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            phase="BLOCKED" if (legacy.get("reservation") and not legacy.get("parked")) else phase,
            route_version=int(legacy.get("route_version", 1)),
            revision=int(legacy.get("revision", 0)),
            started_at=legacy.get("started"),
            ended_at=ended,
            parked_bay_id=legacy.get("parked"),
            previous_bay_id=legacy.get("previous"),
            excluded_bays_json=json.dumps(legacy.get("excluded") or {}),
            error_message=legacy.get("error", ""),
            original_assigned_count=len(assignment.get("stops") or []),
            updated_at=now,
        )
    )
    for idx, stop in enumerate(assignment.get("stops") or []):
        sid = stop["id"]
        slat = float(stop["latitude"])
        slng = float(stop["longitude"])
        if not (-90.0 <= slat <= 90.0 and -180.0 <= slng <= 180.0):
            raise ValueError(f"Invalid stop coordinates for {sid}")
        outcome = results.get(sid)
        order_status = (
            "COMPLETED"
            if outcome == "Completed"
            else "FAILED"
            if outcome == "Failed"
            else "ASSIGNED"
        )
        custody = (
            "COMPLETED"
            if outcome == "Completed"
            else "FAILED"
            if outcome == "Failed"
            else "ASSIGNED_UNSTARTED"
        )
        existing_order = session.execute(
            text(
                "SELECT uid FROM delivery_orders WHERE dispatch_id=:did AND delivery_id=:sid"
            ),
            {"did": dispatch_id, "sid": sid},
        ).scalar_one_or_none()
        if existing_order is None:
            session.add(
                DeliveryOrder(
                    uid=uuid4().hex,
                    dispatch_id=dispatch_id,
                    delivery_id=sid,
                    label=sid,
                    latitude=slat,
                    longitude=slng,
                    package_count=int(stop.get("count", 1)),
                    weight_kg=float(stop.get("weight", 1.0)),
                    service_seconds=int(stop.get("service", 60)),
                    instructions=stop.get("instructions", ""),
                    priority=1,
                    status=order_status,
                    custody_state=custody,
                    assigned_driver_id=driver_id,
                    original_driver_id=driver_id,
                    assigned_bay_id=legacy.get("parked"),
                    sequence_index=idx,
                    completed_at=now if outcome == "Completed" else None,
                    created_at=now,
                    updated_at=now,
                )
            )
    if legacy.get("session") and not ended:
        sess = legacy["session"]
        session.add(
            DriverSession(
                id=uuid4().hex,
                token_hash=sess["hash"],
                dispatch_id=dispatch_id,
                driver_id=driver_id,
                vehicle_id=vehicle_id,
                expires_at=float(sess["expires"]),
                last_contact_at=now,
                created_at=now,
            )
        )
    for ev in legacy.get("events") or []:
        ev_id = ev.get("id", uuid4().hex)
        if session.get(ActivityEvent, ev_id) is None:
            session.add(
                ActivityEvent(
                    id=ev_id,
                    dispatch_id=dispatch_id,
                    driver_id=driver_id,
                    vehicle_id=vehicle_id,
                    bay_id=ev.get("bay"),
                    kind=ev.get("kind", "activity"),
                    message=ev.get("message", ""),
                    note=ev.get("note", ""),
                    resolved=bool(ev.get("resolved", False)),
                    created_at=float(ev.get("time", now)),
                )
            )


def rollback_v2_tables(engine=None) -> None:
    """Drop v2 fleet tables cleanly while preserving legacy dispatch_snapshots, history, and live_dispatch."""
    target = engine or default_db
    Base.metadata.drop_all(bind=target)
