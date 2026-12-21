"""Canonical types, timestamps and unit normalization."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Optional, Tuple

UNIT_CONVERSION_VERSION = "healthzip-units-1.5.0"

TYPE_MAP = {
    "HKQuantityTypeIdentifierHeartRate": ("heart_rate_bpm", "count/min"),
    "HKQuantityTypeIdentifierRestingHeartRate": ("resting_heart_rate_bpm", "count/min"),
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": ("hrv_sdnn_ms", "ms"),
    "hrv_rmssd_ms": ("hrv_rmssd_ms", "ms"),  # Explicit canonical input only.
    "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute": ("heart_rate_recovery_1m", "count"),
    "HKQuantityTypeIdentifierWalkingHeartRateAverage": ("walking_heart_rate_bpm", "count/min"),
    "HKQuantityTypeIdentifierAppleStandTime": ("stand_minutes", "min"),
    "HKCategoryTypeIdentifierAppleStandHour": ("stand_hour", "category"),
    "HKQuantityTypeIdentifierFlightsClimbed": ("flights_climbed", "count"),
    "HKQuantityTypeIdentifierNumberOfTimesFallen": ("number_of_times_fallen", "count"),
    "HKQuantityTypeIdentifierPhysicalEffort": ("physical_effort_met", "MET"),
    "HKQuantityTypeIdentifierSixMinuteWalkTestDistance": ("six_minute_walk_m", "m"),
    "HKQuantityTypeIdentifierStairAscentSpeed": ("stair_ascent_m_s", "m/s"),
    "HKQuantityTypeIdentifierStairDescentSpeed": ("stair_descent_m_s", "m/s"),
    "HKQuantityTypeIdentifierWalkingSpeed": ("walking_speed_m_s", "m/s"),
    "HKQuantityTypeIdentifierWalkingStepLength": ("walking_step_length_m", "m"),
    "HKQuantityTypeIdentifierWalkingDoubleSupportPercentage": ("walking_double_support_fraction", "fraction"),
    "HKQuantityTypeIdentifierWalkingAsymmetryPercentage": ("walking_asymmetry_fraction", "fraction"),
    "HKQuantityTypeIdentifierAppleWalkingSteadiness": ("walking_steadiness_fraction", "fraction"),
    "HKQuantityTypeIdentifierTimeInDaylight": ("daylight_minutes", "min"),
    "HKQuantityTypeIdentifierEnvironmentalAudioExposure": ("environmental_audio_dba", "dBASPL"),
    "HKQuantityTypeIdentifierHeadphoneAudioExposure": ("headphone_audio_dba", "dBASPL"),
    "HKQuantityTypeIdentifierAppleSleepingBreathingDisturbances": ("sleep_breathing_disturbances", "count/hr"),
    "HKCategoryTypeIdentifierSleepApneaEvent": ("sleep_apnea_event", "category"),
    "HKCategoryTypeIdentifierHighHeartRateEvent": ("high_hr_event", "category"),
    "HKCategoryTypeIdentifierLowHeartRateEvent": ("low_hr_event", "category"),
    "HKCategoryTypeIdentifierIrregularHeartRhythmEvent": ("irregular_rhythm_event", "category"),
    "HKCategoryTypeIdentifierAppleWalkingSteadinessEvent": ("walking_steadiness_event", "category"),
    "HKCategoryTypeIdentifierEnvironmentalAudioExposureEvent": ("environmental_audio_event", "category"),
    "HKCategoryTypeIdentifierHeadphoneAudioExposureEvent": ("headphone_audio_event", "category"),
    "HKQuantityTypeIdentifierVO2Max": ("vo2_max_ml_kg_min", "mL/(kg·min)"),
    "HKQuantityTypeIdentifierRespiratoryRate": ("respiratory_rate_bpm", "count/min"),
    "HKQuantityTypeIdentifierOxygenSaturation": ("oxygen_saturation_fraction", "fraction"),
    "HKQuantityTypeIdentifierAppleSleepingWristTemperature": (
        "sleeping_wrist_temperature_c",
        "degC",
    ),
    "HKCategoryTypeIdentifierSleepAnalysis": ("sleep_stage", "category"),
    "HKQuantityTypeIdentifierStepCount": ("steps", "count"),
    "HKQuantityTypeIdentifierActiveEnergyBurned": ("active_energy_kcal", "kcal"),
    "HKQuantityTypeIdentifierBasalEnergyBurned": ("basal_energy_kcal", "kcal"),
    "HKQuantityTypeIdentifierAppleExerciseTime": ("exercise_minutes", "min"),
    "HKQuantityTypeIdentifierDistanceWalkingRunning": ("distance_walking_running_m", "m"),
    "HKQuantityTypeIdentifierDistanceCycling": ("distance_cycling_m", "m"),
    "HKQuantityTypeIdentifierBodyMass": ("body_mass_kg", "kg"),
    "HKQuantityTypeIdentifierHeight": ("height_cm", "cm"),
    "HKQuantityTypeIdentifierBodyFatPercentage": ("body_fat_fraction", "fraction"),
    "HKQuantityTypeIdentifierLeanBodyMass": ("lean_body_mass_kg", "kg"),
    "HKQuantityTypeIdentifierDietaryEnergyConsumed": ("dietary_energy_kcal", "kcal"),
    "HKQuantityTypeIdentifierDietaryProtein": ("dietary_protein_g", "g"),
    "HKQuantityTypeIdentifierDietaryCarbohydrates": ("dietary_carbohydrates_g", "g"),
    "HKQuantityTypeIdentifierDietaryFatTotal": ("dietary_fat_g", "g"),
    "HKQuantityTypeIdentifierDietaryWater": ("dietary_water_ml", "mL"),
    "HKQuantityTypeIdentifierDietaryCaffeine": ("dietary_caffeine_mg", "mg"),
    "HKCategoryTypeIdentifierMenstrualFlow": ("menstrual_flow", "category"),
    "HKCategoryTypeIdentifierIntermenstrualBleeding": ("intermenstrual_bleeding", "category"),
    "HKCategoryTypeIdentifierCervicalMucusQuality": ("cervical_mucus_quality", "category"),
    "HKCategoryTypeIdentifierOvulationTestResult": ("ovulation_test_result", "category"),
    "HKCategoryTypeIdentifierAbdominalCramps": ("abdominal_cramps", "category"),
    "HKCategoryTypeIdentifierMenstrualCramps": ("menstrual_cramps", "category"),
}
SLEEP_VALUES = {
    "HKCategoryValueSleepAnalysisAsleep": "asleep",
    "HKCategoryValueSleepAnalysisAsleepCore": "core",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
    "HKCategoryValueSleepAnalysisAwake": "awake",
    "HKCategoryValueSleepAnalysisInBed": "in_bed",
}
STAND_HOUR_VALUES = {
    "HKCategoryValueAppleStandHourStood": "stood", "stood": "stood", "0": "stood",
    "HKCategoryValueAppleStandHourIdle": "idle", "idle": "idle", "1": "idle",
}


def canonical_type(raw_type: str) -> Optional[str]:
    if raw_type in TYPE_MAP:
        return TYPE_MAP[raw_type][0]
    for key, (name, _) in TYPE_MAP.items():
        if raw_type.endswith(key):
            return name
    return None


def parse_apple_datetime(
    value: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[int], Optional[str]]:
    if not value:
        return None, None, None, None
    text = value.strip().replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", text):
        text = text[:-5] + text[-5:-2] + ":" + text[-2:]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None, None, None, None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    offset_obj = dt.utcoffset()
    offset = int(offset_obj.total_seconds() // 60) if offset_obj else 0
    utc = dt.astimezone(timezone.utc)
    return utc.isoformat().replace("+00:00", "Z"), dt.isoformat(), offset, dt.date().isoformat()


def parse_number(value: Any) -> Optional[float]:
    try:
        if value is None or str(value).strip() == "":
            return None
        number = float(str(value).strip())
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def normalize_value(
    raw_type: str, value: Any, unit: Optional[str]
) -> Tuple[Optional[float], Optional[str], str]:
    canonical_tuple = TYPE_MAP.get(raw_type)
    canonical = canonical_tuple[0] if canonical_tuple else None
    target = canonical_tuple[1] if canonical_tuple else None
    number = parse_number(value)
    if number is None or canonical is None:
        return None, None, "unknown"
    u = (unit or "").strip().lower()
    if canonical in {"body_mass_kg", "lean_body_mass_kg"} and u in {"lb", "lbs", "pound", "pounds"}:
        return number * 0.45359237, "kg", "converted"
    if canonical == "height_cm" and u in {"m", "meter", "metre"}:
        return number * 100, "cm", "converted"
    if target == "m" and u in {"km", "kilometer", "kilometre"}:
        return number * 1000, "m", "converted"
    if canonical.endswith("energy_kcal") and u in {"kj", "kilojoule", "kilojoules"}:
        return number / 4.184, "kcal", "converted"
    if canonical in {"hrv_sdnn_ms", "hrv_rmssd_ms"} and u in {"s", "sec", "second", "seconds"}:
        return number * 1000, "ms", "converted"
    if target == "fraction" and (
        u in {"%", "percent", "percentage"}
    ):
        return number / 100, "fraction", "converted"
    if canonical == "sleeping_wrist_temperature_c" and u in {"f", "degf", "°f"}:
        return (number - 32) * 5 / 9, "degC", "converted"
    if target == "min" and u in {"s", "sec", "seconds"}:
        return number / 60, "min", "converted"
    if canonical == "vo2_max_ml_kg_min" and u in {"ml/min·kg", "ml/(kg·min)", "ml/(kg*min)", "ml/kg/min"}:
        return number, "mL/(kg·min)", "known"
    if target == "m" and u == "cm":
        return number / 100, "m", "converted"
    if target == "m/s" and u in {"km/hr", "km/h"}:
        return number / 3.6, "m/s", "converted"
    if canonical == "physical_effort_met" and u in {"kcal/hr·kg", "kcal/(kg*hr)", "kcal/kg/hr"}:
        # Apple defines one metabolic equivalent as 1 kcal/(kg*h) for this field.
        return number, "MET", "converted"
    if target == "min" and u in {"hr", "h"}:
        return number * 60, "min", "converted"
    aliases = {"dBASPL": {"dbaspl", "dba", "db(a) spl"}, "count/hr": {"count/hr", "count/h"},"count/min": {"count/min", "bpm", "beats/min", "breaths/min"},
               "degC": {"degc", "°c", "c"}, "fraction": {"fraction", "1"}}
    if target and u in aliases.get(target, {target.lower()}):
        return number, target, "known"
    return None, None, "unit_unverified"


def quantity_value(row: dict) -> dict:
    """One audited numeric adapter, including reprocessing legacy mislabeled rows.

    Raw unit/value take precedence when present. Without raw provenance a row
    marked unverified cannot regain eligibility by claiming a normalized unit.
    """
    canonical = row.get("canonical_type", row.get("metric_type"))
    raw_type = next((key for key, item in TYPE_MAP.items() if item[0] == canonical), None)
    has_raw = row.get("raw_value") is not None and "raw_unit" in row
    source_value = row.get("raw_value") if has_raw else row.get("normalized_value", row.get("value"))
    source_unit = row.get("raw_unit") if has_raw else row.get("normalized_unit", row.get("unit"))
    if not has_raw and row.get("unit_status") not in (None, "known", "converted"):
        value, unit, status = None, None, "unit_unverified"
    else:
        value, unit, status = normalize_value(raw_type, source_value, source_unit)
    reason = "numeric_value_or_unit_unverified"
    if canonical == "body_mass_kg" and value is not None and value <= 0:
        value, status, reason = None, "invalid_value", "nonpositive_body_mass"
    return {"value": value, "unit": unit, "status": status,
            "raw_value": row.get("raw_value", source_value), "raw_unit": row.get("raw_unit", source_unit),
            "conversion_id": f"{canonical}:{source_unit}->{unit}" if value is not None else None,
            "conversion_version": UNIT_CONVERSION_VERSION,
            "reprocessed_from_raw": bool(has_raw and (row.get("normalized_value") != value or row.get("normalized_unit") != unit)),
            "reason_codes": [] if value is not None else [reason]}


# Order is part of the existing legacy set digest, independent of CSV columns.
LEGACY_SET_FIELDS = (
    "set_date", "started_at", "exercise_name", "equipment", "variation", "side",
    "set_number", "weight_kg", "reps", "rir", "rpe", "warmup", "range_of_motion", "notes",
)


def stable_fingerprint(parts: Any) -> str:
    if not isinstance(parts, (list, tuple)):
        parts = [parts]
    encoded = json.dumps(
        list(parts), ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
