from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional, Iterable, Dict, List, Tuple

from enum import Enum
import re

# Based on BG's Recommended Maintenance Services

class ServiceTag(Enum):
    ENGINE_PERFORMANCE = "engine_performance_service"
    FUEL_SYSTEM = "fuel_system"

    TIRE_BALANCE = "tire_balance"
    TIRE_ROTATION = "tire_rotation"
    ONE_TIRE_REPLACED = "one_tire_replaced"
    ONE_OR_MORE_TIRES_REPLACED = "one_or_more_tires_replaced"
    MULTIPLE_TIRES_REPLACED = "multiple_tires_replaced"
    WHEEL_ALIGNMENT = "wheel_alignment"


    OIL_CHANGE = "oil_change"
    CLIMATE_CONTROL_SERVICE = "climate_control_service"
    COOLANT_FLUSH = "coolant_flush"
    BATTERY_CHANGED = "battery_changed"
    BRAKE_FLUSH = "brake_flush"
    TRANSMISSION_FLUSH = "transmission_flush"
    POWER_STEERING_FLUSH = "power_steering_flush"
    DIFFERENTIAL_FLUSH = "differential_flush"
    REAR_DIFFERENTIAL_FLUSH = "rear_differential_flush"
    FRONT_DIFFERENTIAL_FLUSH = "front_differential_flush"

    FRONT_OR_REAR_PADS_REPLACED = "front_or_rear_pads_replaced"
    FRONT_OR_REAR_ROTORS_REPLACED = "front_or_rear_rotors_replaced"
    FRONT_PADS_REPLACED = "front_pads_replaced"
    FRONT_ROTORS_REPLACED = "front_rotors_replaced"
    REAR_PADS_REPLACED = "rear_pads_replaced"
    REAR_ROTORS_REPLACED = "rear_rotors_replaced"

    DRIVE_SERPENTINE_BELT = "drive_serpentine_belt"
    TIMING_BELT_CHAIN = "timing_belt_chain"

    ENGINE_AIR_FILTER = "engine_air_filter"
    CABIN_AIR_FILTER = "cabin_air_filter"
    EMISSIONS_INSPECTION_PASSED = "emissions_inspection_passed"
    EMISSIONS_INSPECTION_FAILED = "emissions_inspection_failed"
    SAFETY_INSPECTION_PASSED = "safety_inspection_passed"
    SAFETY_INSPECTION_FAILED = "safety_inspection_failed"
    MANUFACTURER_RECALL = "manufacturer_recall"

class ServiceDomain(Enum):
    ENGINE = "engine"
    TRANSMISSION = "transmission"
    BRAKES = "brakes"
    TIRES = "tires"
    COOLING_SYSTEM = "cooling_system"
    FUEL_SYSTEM = "fuel_system"
    ELECTRICAL = "electrical"
    STEERING_SUSPENSION = "steering_suspension"
    EXHAUST = "exhaust"
    HVAC = "hvac"
    DRIVELINE = "driveline"
    BELTS_HOSES = "belts_hoses"
    FLUIDS_LUBRICATION = "fluids_lubrication"

PHRASE_TO_TAGS: List[Tuple[re.Pattern, Tuple[str, ...]]] = [

    # Wheel and tire services
    (re.compile(r"\btire(\(?s\)?)? rotated\b|\bwheel(\(?s\)?)? rotated\b", re.I), (ServiceTag.TIRE_ROTATION,)),
    (re.compile(r"\btire(\(?s\)?)? balanced\b|\bfour tires balanced\b|\bwheel(\(?s\)?)? balanced", re.I), (ServiceTag.TIRE_BALANCE,)),
    (re.compile(r"\balignment performed\b|\bfour wheel alignment\b", re.I), (ServiceTag.WHEEL_ALIGNMENT,)),
    (re.compile(r"\b(two|three|four|five) tires\b \b(replaced|changed)\b", re.I), (ServiceTag.MULTIPLE_TIRES_REPLACED,)),
    (re.compile(r"\btire(\(?s\)?)? \b(replaced|changed)\b", re.I), (ServiceTag.ONE_OR_MORE_TIRES_REPLACED,)),
    (re.compile(r"\b(one)? tire\b \b(replaced|changed)\b", re.I), (ServiceTag.ONE_TIRE_REPLACED,)),

     # Fluid services
    (re.compile(r"\bantifreeze\/coolant.*flushed\/changed\b", re.I), (ServiceTag.COOLANT_FLUSH,)),
    (re.compile(r"\bbattery replaced\b", re.I), (ServiceTag.BATTERY_CHANGED,)),
    (re.compile(r"\bbrake fluid (?:flushed(?:\/changed)?|changed)\b", re.I), (ServiceTag.BRAKE_FLUSH,)),
    (re.compile(r"\btransmission fluid\b (changed|flushed)", re.I), (ServiceTag.TRANSMISSION_FLUSH,)),
    (re.compile(r"\bpower steering fluid\b (changed|flushed)\b", re.I), (ServiceTag.POWER_STEERING_FLUSH,)),
    (re.compile(r"\brear differential fluid\b (?:flushed(?:\/changed)?|changed)", re.I), (ServiceTag.REAR_DIFFERENTIAL_FLUSH,)),
    (re.compile(r"\bfront differential fluid\b (?:flushed(?:\/changed)?|changed)", re.I), (ServiceTag.FRONT_DIFFERENTIAL_FLUSH,)),
    (re.compile(r"\bdifferential fluid\b (?:flushed(?:\/changed)?|changed)", re.I), (ServiceTag.DIFFERENTIAL_FLUSH,)),

    # Brake services
    (re.compile(r"\bbrake rotor(\(?s\)?)? replaced\b", re.I), (ServiceTag.FRONT_OR_REAR_ROTORS_REPLACED,)),
    (re.compile(r"\bbrake pad(\(?s\)?)? replaced\b", re.I), (ServiceTag.FRONT_OR_REAR_PADS_REPLACED,)),
    (re.compile(r"\bfront brake rotor(\(?s\)?)? replaced\b", re.I), (ServiceTag.FRONT_ROTORS_REPLACED,)),
    (re.compile(r"\bfront brake pad(\(?s\)?)? replaced\b", re.I), (ServiceTag.FRONT_PADS_REPLACED,)),
    (re.compile(r"\brear brake rotor(\(?s\)?)? replaced\b", re.I), (ServiceTag.REAR_ROTORS_REPLACED,)),
    (re.compile(r"\brear brake pad(\(?s\)?)? replaced\b", re.I), (ServiceTag.REAR_PADS_REPLACED,)),


    # Belt services
    (re.compile(r"\b(drive|serpentine)\b \bbelt(\(?s\)?)? \b(changed|replaced)\b", re.I), (ServiceTag.DRIVE_SERPENTINE_BELT,)),
    (re.compile(r"\b(timing belt|timing chain) (changed|replaced)", re.I), (ServiceTag.TIMING_BELT_CHAIN,)),

    (re.compile(r"\boil and filter changed\b", re.I), (ServiceTag.OIL_CHANGE,)),
    (re.compile(r"\bfuel system cleaned\/serviced\b|\bfuel injection system flushed\/serviced\b", re.I), (ServiceTag.FUEL_SYSTEM,)),
    (re.compile(r"\bA\/C\b|\bclimate\b", re.I), (ServiceTag.CLIMATE_CONTROL_SERVICE,)),

    (re.compile(r"\bpassed emissions inspection", re.I), (ServiceTag.EMISSIONS_INSPECTION_PASSED,)),
    (re.compile(r"\bpassed safety inspection", re.I), (ServiceTag.SAFETY_INSPECTION_PASSED,)),
    (re.compile(r"\bfailed emissions inspection", re.I), (ServiceTag.EMISSIONS_INSPECTION_FAILED,)),
    (re.compile(r"\bfailed safety inspection", re.I), (ServiceTag.SAFETY_INSPECTION_FAILED,)),

]

@dataclass(frozen=True)
class MaintenanceSchedule:
    ENGINE_PERFORMANCE_SERVICE = 10000
    FUEL_SYSTEM_SERVICE = 15000
    TIRE_BALANCE = 6000
    TIRE_ROTATION = 6000
    WHEEL_ALIGNMENT = 15000
    climate_control_service = 15000
    cooling_system_service = 30000
    battery_service = 30000
    brake_service = 30000
    transmission_service = 30000
    power_steering_service = 30000
    driveline_service = 30000
    belts_and_hoses = 60000
    timing_belt_chain = 60000









