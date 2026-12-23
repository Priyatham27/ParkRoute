"""Pydantic request/response schemas and CSV validation for ParkRoute 2.0 fleet APIs."""

from __future__ import annotations

import csv
import io
import math
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from .domain import Model
from .fleet_db import DRIVER_COLORS

ID_PATTERN = r"^[A-Za-z0-9_-]{1,32}$"


class FleetSettingsUpdate(Model):
    earning_rate_paise: int = Field(ge=0, le=1000000)
    depot_name: str = Field(min_length=1, max_length=100)
    depot_lat: float = Field(ge=-90, le=90)
    depot_lng: float = Field(ge=-180, le=180)
    default_strategy: Literal["EFFICIENCY", "BALANCED", "FAIRNESS"] = "BALANCED"


class DriverCreate(Model):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    vehicle_id: str = Field(pattern=ID_PATTERN)
    vehicle_type: str = Field("Electric Cargo Van", min_length=1, max_length=48)
    payload_kg: float = Field(gt=0, le=5000)
    carry_kg: float = Field(gt=0, le=60)
    max_packages: int = Field(ge=1, le=40)
    max_walk_m: int = Field(ge=50, le=5000)
    available: bool = True
    color: str = Field(DRIVER_COLORS[0], min_length=4, max_length=20)


class DriverPatch(Model):
    name: str | None = Field(None, min_length=1, max_length=80)
    vehicle_type: str | None = Field(None, min_length=1, max_length=48)
    payload_kg: float | None = Field(None, gt=0, le=5000)
    carry_kg: float | None = Field(None, gt=0, le=60)
    max_packages: int | None = Field(None, ge=1, le=40)
    max_walk_m: int | None = Field(None, ge=50, le=5000)
    available: bool | None = None
    color: str | None = Field(None, min_length=4, max_length=20)


class DeliveryCreate(Model):
    delivery_id: str = Field(pattern=ID_PATTERN)
    label: str = Field("", max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    package_count: int = Field(ge=1, le=100)
    weight_kg: float = Field(gt=0, le=500)
    service_seconds: int = Field(ge=1, le=7200)
    instructions: str = Field("", max_length=160)
    priority: int = Field(1, ge=1, le=5)
    deadline_epoch: float | None = Field(None, gt=0)


class DeliveryPatch(Model):
    label: str | None = Field(None, max_length=100)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    package_count: int | None = Field(None, ge=1, le=100)
    weight_kg: float | None = Field(None, gt=0, le=500)
    service_seconds: int | None = Field(None, ge=1, le=7200)
    instructions: str | None = Field(None, max_length=160)
    priority: int | None = Field(None, ge=1, le=5)
    deadline_epoch: float | None = None


class CsvImportRequest(Model):
    csv_text: str = Field(min_length=1, max_length=200000)
    confirm: bool = False
    replace_existing: bool = True


class BayUpsert(Model):
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    capacity: int = Field(ge=1, le=10)
    access: str = Field("", max_length=200)
    permitted: bool = True
    restricted_vehicle: str = Field("", max_length=32)
    opens: int = Field(0, ge=0, le=23)
    closes: int = Field(24, ge=1, le=24)
    max_minutes: int = Field(45, ge=1, le=1440)
    search_seconds: int = Field(30, ge=0, le=3600)
    failure_seconds: int = Field(0, ge=0, le=3600)
    status: Literal["AVAILABLE_REPORTED", "OCCUPIED_REPORTED", "CLOSED", "UNKNOWN"] = "AVAILABLE_REPORTED"
    ttl_minutes: int = Field(30, ge=1, le=120)
    busy_lanes: int = Field(0, ge=0, le=10)
    busy_until: float = Field(0.0, ge=0)
    note: str = Field("", max_length=240)
    is_fictional_demo: bool = False

    @model_validator(mode="after")
    def check_bay(self):
        if self.opens >= self.closes:
            raise ValueError("Opening hour must be earlier than closing hour.")
        if self.busy_lanes > self.capacity:
            raise ValueError("Reserved busy lanes cannot exceed bay capacity.")
        return self


class ParkingCsvRequest(Model):
    csv_text: str = Field(min_length=1, max_length=200000)
    confirm: bool = False
    update_ids: list[str] = Field(default_factory=list, max_length=100)


def parse_parking_csv(text: str, now: float) -> list[BayUpsert]:
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff").strip()), strict=True)
    try:
        headers = [field.strip() for field in next(reader, [])]
        required = {"id", "name", "latitude", "longitude", "capacity", "permitted", "status"}
        missing = required.difference(headers)
        if missing:
            raise ValueError("Missing columns: " + ", ".join(sorted(missing)))
        if len(set(headers)) != len(headers) or set(headers).difference(BayUpsert.model_fields):
            raise ValueError("Duplicate or unknown column. Check the parking template.")
        bays = []
        seen = set()
        for row in reader:
            if not row:
                continue
            if len(bays) >= 100:
                raise ValueError("Import up to 100 parking bays at a time.")
            if len(row) != len(headers):
                raise ValueError(f"Row {reader.line_num}: expected {len(headers)} fields.")
            data = {key: value.strip() for key, value in zip(headers, row)}
            try:
                bay = BayUpsert.model_validate(data)
            except ValidationError as exc:
                err = exc.errors()[0]
                field = err["loc"][0] if err["loc"] else "bay"
                raise ValueError(f"Row {reader.line_num}, {field}: {err['msg']}") from exc
            if bay.id in seen:
                raise ValueError(f"Row {reader.line_num}: duplicate bay ID {bay.id}.")
            if bay.busy_lanes and bay.busy_until <= now:
                raise ValueError(f"Row {reader.line_num}: busy_until must be in the future.")
            bays.append(bay)
            seen.add(bay.id)
    except csv.Error as exc:
        raise ValueError(f"Row {reader.line_num}: invalid CSV ({exc}).") from exc
    if not bays:
        raise ValueError("Include at least one parking bay.")
    return bays


class OptimizePreviewRequest(Model):
    strategy: Literal["EFFICIENCY", "BALANCED", "FAIRNESS"] = "BALANCED"
    driver_ids: list[str] | None = Field(None, min_length=1)
    compare_all: bool = False


class OptimizeConfirmRequest(Model):
    preview_id: str = Field(min_length=1, max_length=64)
    strategy: Literal["EFFICIENCY", "BALANCED", "FAIRNESS"] | None = None


class ReplanRequest(Model):
    driver_ids: list[str] | None = None
    reason: str = Field("Dispatcher replan", max_length=160)
    delay_driver_id: str | None = None
    delay_minutes: int = Field(0, ge=0, le=180)
    allow_partial: bool = False


class HandoffRequest(Model):
    replan: bool = True
    proposal_id: str | None = None
    confirm_proposal: bool = False
    recover_in_progress: bool = False
    allow_partial: bool = False
    target_driver_ids: list[str] | None = None
    note: str = Field("Physical parcels confirmed available for reassignment", max_length=240)


class IssueResolveRequest(Model):
    note: str = Field("Acknowledged by dispatcher", min_length=1, max_length=240)
    clear_exclusion: bool = False
    replan: bool = False


class DemoResetRequest(Model):
    dispatch_id: str = Field(min_length=1, max_length=64)
    confirmation: Literal["RESET"]


class DemoLoadRequest(Model):
    confirm_replace: bool = False


def parse_and_validate_csv(
    csv_text: str,
    now_epoch: float,
    max_stops: int = 20,
    max_carry_kg: float | None = None,
    max_packages: int | None = None,
) -> dict:
    """Parse CSV deliveries with row-level validation without mutating database state."""
    cleaned = csv_text.strip().lstrip("\ufeff")
    if not cleaned:
        return {
            "valid": False,
            "rows": [],
            "errors": [{"row": 0, "field": "csv_text", "message": "CSV file is empty."}],
        }
    reader = csv.DictReader(io.StringIO(cleaned))
    required = {
        "delivery_id",
        "latitude",
        "longitude",
        "package_count",
        "weight_kg",
        "service_time_seconds",
    }
    headers = set(reader.fieldnames or [])
    missing_cols = sorted(required - headers)
    if missing_cols:
        return {
            "valid": False,
            "rows": [],
            "errors": [
                {
                    "row": 1,
                    "field": missing_cols[0],
                    "message": f"Missing required CSV column(s): {', '.join(missing_cols)}.",
                }
            ],
        }

    rows_out: list[dict] = []
    errors: list[dict] = []
    seen_ids: dict[str, int] = {}

    for idx, raw in enumerate(reader, start=2):
        did = (raw.get("delivery_id") or "").strip()
        if not did:
            errors.append({"row": idx, "field": "delivery_id", "message": "Missing delivery_id."})
            continue
        if did in seen_ids:
            errors.append(
                {
                    "row": idx,
                    "field": "delivery_id",
                    "message": f"Duplicate delivery_id '{did}' (first seen on row {seen_ids[did]}).",
                }
            )
            continue
        seen_ids[did] = idx

        try:
            lat = float((raw.get("latitude") or "").strip())
            lng = float((raw.get("longitude") or "").strip())
            if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(lng) and -180 <= lng <= 180):
                raise ValueError("Latitude/longitude out of range.")
        except ValueError:
            errors.append({"row": idx, "field": "latitude", "message": f"Row {idx} ({did}): invalid coordinates."})
            continue

        try:
            pkgs = int((raw.get("package_count") or "").strip())
            if pkgs < 1 or pkgs > 100:
                raise ValueError()
        except ValueError:
            errors.append({"row": idx, "field": "package_count", "message": f"Row {idx} ({did}): package_count must be 1–100."})
            continue

        try:
            wt = float((raw.get("weight_kg") or "").strip())
            if not math.isfinite(wt) or wt <= 0 or wt > 500:
                raise ValueError()
        except ValueError:
            errors.append({"row": idx, "field": "weight_kg", "message": f"Row {idx} ({did}): weight_kg must be > 0 and <= 500."})
            continue

        try:
            svc = int((raw.get("service_time_seconds") or "").strip())
            if svc < 1 or svc > 7200:
                raise ValueError()
        except ValueError:
            errors.append({"row": idx, "field": "service_time_seconds", "message": f"Row {idx} ({did}): service_time_seconds must be 1–7200."})
            continue

        prio = 1
        raw_prio = (raw.get("priority") or "").strip()
        if raw_prio:
            try:
                prio = int(raw_prio)
                if not 1 <= prio <= 5:
                    raise ValueError()
            except ValueError:
                errors.append({"row": idx, "field": "priority", "message": f"Row {idx} ({did}): priority must be 1–5."})
                continue

        deadline_epoch = None
        raw_dl_min = (raw.get("deadline_minutes_from_now") or "").strip()
        raw_dl_epoch = (raw.get("deadline_epoch") or "").strip()
        if raw_dl_min:
            try:
                mins = float(raw_dl_min)
                if not math.isfinite(mins) or mins <= 0:
                    raise ValueError()
                deadline_epoch = now_epoch + mins * 60.0
            except ValueError:
                errors.append({"row": idx, "field": "deadline_minutes_from_now", "message": f"Row {idx} ({did}): deadline_minutes_from_now must be > 0."})
                continue
        elif raw_dl_epoch:
            try:
                ep = float(raw_dl_epoch)
                if not math.isfinite(ep) or ep <= now_epoch:
                    raise ValueError()
                deadline_epoch = ep
            except ValueError:
                errors.append({"row": idx, "field": "deadline_epoch", "message": f"Row {idx} ({did}): deadline_epoch must be in the future."})
                continue

        if max_carry_kg is not None and wt > max_carry_kg:
            errors.append(
                {
                    "row": idx,
                    "field": "weight_kg",
                    "message": f"Row {idx} ({did}): weight {wt:g} kg exceeds highest registered driver walking limit ({max_carry_kg:g} kg).",
                }
            )
            continue
        if max_packages is not None and pkgs > max_packages:
            errors.append(
                {
                    "row": idx,
                    "field": "package_count",
                    "message": f"Row {idx} ({did}): {pkgs} packages exceeds highest walking trip package limit ({max_packages}).",
                }
            )
            continue

        try:
            validated = DeliveryCreate(
                delivery_id=did,
                label=(raw.get("label") or did).strip()[:100],
                latitude=lat,
                longitude=lng,
                package_count=pkgs,
                weight_kg=wt,
                service_seconds=svc,
                instructions=(raw.get("instructions") or "").strip()[:160],
                priority=prio,
                deadline_epoch=deadline_epoch,
            )
            rows_out.append(validated.model_dump())
        except ValueError as exc:
            errors.append({"row": idx, "field": "delivery_id", "message": f"Row {idx} ({did}): {exc}"})

    if len(rows_out) > max_stops:
        errors.append(
            {
                "row": 0,
                "field": "delivery_id",
                "message": f"CSV contains {len(rows_out)} rows, exceeding the live dispatch limit of {max_stops} stops.",
            }
        )
    if not rows_out and not errors:
        errors.append({"row": 0, "field": "csv_text", "message": "No delivery rows found in CSV."})

    return {
        "valid": len(errors) == 0 and len(rows_out) > 0,
        "rows": rows_out,
        "errors": errors,
        "summary": {
            "row_count": len(rows_out),
            "total_packages": sum(r["package_count"] for r in rows_out),
            "total_weight_kg": round(sum(r["weight_kg"] for r in rows_out), 2),
        },
    }
