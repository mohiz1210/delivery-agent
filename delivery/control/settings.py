"""Adapt the instructor's project extension to the Control Tower."""

from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np

from instructor.oel_instance import make_project_extension


EVENTS = ("road_closure", "vehicle_breakdown", "rush_parcel", "depot_outage", "rival_swarm")


@dataclass(frozen=True)
class Disruption:
    slot: int
    type: str
    target: int


@dataclass(frozen=True)
class ProjectSettings:
    fleet_size: int
    vehicle_capacity: int
    vehicle_capabilities: tuple[tuple[str, ...], ...]
    special_parcel_classes: tuple[str, ...]
    parcels_per_day: int
    stress_parcels: int
    time_slots: int
    window_width: int
    charging_bays: int
    extra_risk_causes: tuple[str, str]
    risk_factor: float
    disruptions: tuple[Disruption, ...]
    source: str
    waves_per_slot: int = 4

    @property
    def disruption_events(self) -> tuple[str, ...]:
        return tuple(event.type for event in self.disruptions)


def load_settings(instance, path: Path | None = None) -> ProjectSettings:
    if path is None:
        project = make_project_extension(instance.cms_ids)
        source = "Instructor generator (--project)"
    else:
        document = json.loads(path.read_text(encoding="utf-8"))
        city_id = document.get("oel_instance", {}).get("instance_id", instance.id)
        if city_id != instance.id:
            raise ValueError(f"Project settings belong to city {city_id}, expected {instance.id}.")
        project = document.get("project_extension", document)
        source = f"Imported instructor settings: {path.name}"
    settings = ProjectSettings(
        fleet_size=project["fleet_size"],
        vehicle_capacity=project["vehicle_capacity"],
        vehicle_capabilities=tuple(tuple(classes) for classes in project["vehicle_capabilities"]),
        special_parcel_classes=tuple(project["special_parcel_classes"]),
        parcels_per_day=project["parcels_per_day"],
        stress_parcels=project["stress_test_parcels"],
        time_slots=project["horizon_slots"],
        window_width=project["time_window_width_slots"],
        charging_bays=project["charging_bays"],
        extra_risk_causes=tuple(project["bn_extra_causes"]),
        risk_factor=project["risk_lambda"],
        disruptions=tuple(Disruption(**event) for event in project["disruptions"]),
        source=source,
    )
    integer_fields = ("fleet_size", "vehicle_capacity", "parcels_per_day", "stress_parcels", "time_slots",
                      "charging_bays", "window_width")
    if any(type(getattr(settings, field)) is not int or getattr(settings, field) < 1 for field in integer_fields):
        raise ValueError("Fleet size, capacity, parcel and slot counts, bays and window width must be positive integers.")
    if len(settings.vehicle_capabilities) != settings.fleet_size:
        raise ValueError("Provide one capability list per vehicle.")
    if not set(settings.special_parcel_classes) <= set().union(*settings.vehicle_capabilities):
        raise ValueError("Each special parcel class needs a qualified vehicle.")
    if len(set(settings.extra_risk_causes)) != 2 or {"weather", "rush_hour", "congestion", "delay"}.intersection(
        settings.extra_risk_causes
    ):
        raise ValueError("Provide two extra causes distinct from the core risk nodes.")
    if not np.isfinite(settings.risk_factor) or settings.risk_factor < 0:
        raise ValueError("Risk factor must be finite and nonnegative.")
    if len(settings.disruption_events) != 3 or not set(settings.disruption_events) <= set(EVENTS):
        raise ValueError("Provide three supported disruption records.")
    return settings
