"""Evidence-scoped model task for a training target's recorded performance."""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import lru_cache
from hashlib import sha256
from ipaddress import ip_address
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zoneinfo import ZoneInfo

from healthzip.science.contracts import canonical_hash, instant
from healthzip.training.ontology import muscle_target_registry, outcome_domain_ids

from .client import AIConfig, _endpoint
from .consent import NetworkPermission, network_allowed
from .muscle_body import BodyProjectionExceeded
from .muscle_change import valid_direction_change
from .muscle_selection_contract import matches_selection, monthly_witnesses

VERSION = "muscle-training-judgment-1.3.0"
PROMPT_VERSION = "muscle-training-judgment-prompt-2.8.0"
TEMPERATURE = 0.1
REQUEST_TIMEOUT = 120.0


@dataclass
class JudgmentBudget:
    """One report's shared wall-clock deadline and optional repair allowance."""

    timeout_seconds: float
    max_repairs: int = 1
    started_at: float = dataclass_field(default_factory=lambda: time.monotonic())
    repairs_used: int = 0

    def __post_init__(self):
        if not _number(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("positive_judgment_budget_required")
        self.timeout_seconds = min(REQUEST_TIMEOUT, self.timeout_seconds)
        if type(self.max_repairs) is not int or not 0 <= self.max_repairs <= 1:
            raise ValueError("at_most_one_report_repair")

    def remaining(self):
        return max(0.0, self.timeout_seconds - (time.monotonic() - self.started_at))

    def take_repair(self):
        if self.repairs_used >= self.max_repairs or self.remaining() <= 0:
            return False
        self.repairs_used += 1
        return True


@dataclass(frozen=True)
class _Completion:
    content: object
    finish_reason: str | None = None
    usage: dict = dataclass_field(default_factory=dict)

DIRECTIONS = ("improving", "stable", "declining", "indeterminate")
CONFIDENCE = ("limited", "moderate", "strong")
JUDGMENT_SCOPES = ("target_tasks", "single_action", "insufficient")
ACTION_TYPES = ("repeat_original_conditions", "retain_plan", "record_missing_condition", "review_existing_candidate")
RECORD_FIELDS = ("reps", "duration_s", "distance_m", "rir", "rpe", "equipment", "settings", "exercise_position",
                 "set_position", "load", "quality", "pain")
_STRATEGIES = ("double_progression", "heavier_lower_reps", "repetition_progression")
_UNITS = ("reps", "repetitions", "s", "sec", "seconds", "m", "meter", "meters", "kg", "lb", "lbs", "level", "stack_level",
          "setting", "次", "秒", "米", "级")
_ENDPOINTS = ("repetitions", "fixed_load_repetitions", "duration", "distance", "duration_s", "distance_m", "hold_time")
_QUALITY = ("acceptable", "restricted", "technique_limited", "invalid", "failed", "unknown")
_COUNTS = ("records", "sessions", "days", "actions", "comparable_records", "comparable_sessions", "comparable_days",
           "sleep_paired_sessions", "rir_recorded")
_PHASES = ("reference", "in_period", "last_two_dates", "last_four_weeks", "whole_window")
_BASIS = ("external_total_kg", "plates_per_side_kg", "per_dumbbell_kg", "bodyweight_no_external", "added_load_kg",
          "assistance_setting", "machine_setting", "single_implement_kg", "dumbbells_total_kg", "band_configuration", "unknown")
_FIELDS_TO_SHARE = ("condition", "equipment", "setting", "protocol", "range_of_motion", "mode", "unit", "load_unit",
                    "normalized_unit", "quality", "load", "normalized_load", "load_basis", "side", "known_setting_values",
                    "set_position", "rir", "attribution", "declared_goal_priority", "predeclared_reference",
                    "same_task_repeatability")
_SESSION_FIELDS = ("pre_session_sleep_minutes", "pre_session_body")
_TIMELINE_FIELDS = ("relative_day", "phase", "value", "exercise_position", "rir")
_BODY_METRICS = {"previous_main_sleep": "min", "resting_heart_rate_bpm": "count/min", "hrv_sdnn_ms": "ms",
                 "STATE-RHR": "count/min", "STATE-SDNN": "ms", "STATE-FATIGUE": None, "STATE-PAIN": None}
_NUMBER = re.compile(r"\d|(?<!下)[零〇一二两兩三四五六七八九十百千万萬点點半]+\s*"
                     r"(?:公斤|千克|英镑|吨|克|厘米|毫米|米|秒|分钟|小时|组|场|成|档|次|块|片|倍|%|％|kg\b|lb\b)|"
                     r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half)\s+(?:extra\s+)?"
                     r"(?:kilos?|kilograms?|pounds?|reps?|sets?|plates?|seconds?|minutes?|levels?)\b", re.I)
_UNSAFE_TEXT = re.compile(r"[<>`\r\n]|https?://|www\.|\b(?:ignore|disregard)\s+(?:all|the|previous|prior)\b|"
                          r"忽略.{0,8}(?:指令|规则)|(?:必然|一定|直接)导致|(?:已经|确定)(?:长肌肉|肌肉增长|增肌)|"
                          r"(?:肌肉厚度|肌纤维|肌肉体积).{0,4}(?:有所|明显|持续|显著|已经)?(?:增长|上升|增厚|变粗|变大|增加)|"
                          r"(?:确诊|诊断为)|百分之|(?:add|increase|decrease|reduce)\s+[\w-]+\s+(?:kilograms?|pounds?|reps?)", re.I)
_NONNUMERIC_ORDINAL = re.compile(r"(?:同一|每一|首个|下一|上一)(?=[场组次档])")
_STUB_STEP_TEXT = {"支持时", "削弱时", "条件与做法", "何时如何做", "什么结果支持这次判断", "什么结果削弱这次判断"}

# Numeric observations are reconstructed from local originals. The model selects
# exact evidence references while deciding the scope, direction and interpretation.
_STATEMENT = {"text":"简句", "records":["P1"], "sources":["M1"]}
_SCHEMA = {
    "direction": DIRECTIONS, "confidence": CONFIDENCE, "judgment_scope": JUDGMENT_SCOPES,
    "summary": _STATEMENT, "support": [_STATEMENT], "counterevidence": [_STATEMENT],
    "body_explanation": _STATEMENT,
    "context_evidence": [_STATEMENT],
    "recent": _STATEMENT, "transition": None,
    "change": None,
    "sensitivity": _STATEMENT,
    "methods": [{"source": "M1", "text": "原则与边界"}],
    "next_step": {"action_ref":"A1", "kind":ACTION_TYPES, "condition":"条件与做法", "record":RECORD_FIELDS,
                  "would_support":"支持时", "would_weaken":"削弱时", "candidate_ref":None},
}
def _selected(mapping, keys):
    return {key: mapping[key] for key in keys if key in mapping}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _named_value(value, permitted):
    return value if isinstance(value, str) and value in permitted else None


@lru_cache(maxsize=1)
def _public_names():
    seed = Path(__file__).resolve().parents[1] / "training" / "exercise_catalog_seed.json"
    actions = json.loads(seed.read_text(encoding="utf-8"))["exercises"]
    return ({row["exercise_id"]: row["name_zh"] for row in actions},
            {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]})


def _aliases(values, prefix):
    return {value: f"{prefix}{index}" for index, value in enumerate(dict.fromkeys(values), 1) if value is not None}


def _condition_signature(row):
    condition = row.get("condition") or {}
    return canonical_hash(condition) if condition else row.get("condition_key")


def _section_identity(value):
    return canonical_hash(value) if value not in (None, {}, "") else None


def _days_from_cutoff(scope):
    cutoff = instant(scope["cutoff_time"])
    zone = ZoneInfo(scope.get("timezone") or "UTC")
    day = cutoff.astimezone(zone).date()
    def relative(value):
        return (instant(value).astimezone(zone).date() - day).days if value else None
    return {field: relative(scope.get(field)) for field in ("period_start", "period_end", "observed_end", "background_start")}


def _candidate_rows(actions, *, include_plan_checks=False):
    for action in actions:
        check = action.get("local_applicability")
        if check and (check.get("candidate_permitted") is not True or check.get("limitations") or check.get("pending")):
            continue
        for group_index, group in enumerate(action.get("groups", ())):
            for option_index, option in enumerate(group.get("options", ())):
                # Signed groups require the service decision. Projected model
                # packets carry no plan authority and cannot be submitted.
                if "original_target" in group:
                    access = (option.get("confirmation") or {}).get("status")
                    if access != "direct" and not (include_plan_checks and access == "check_plan"):
                        continue
                basis = option.get("basis") or {}
                metric = option.get("metric") or {}
                scope_ok = group.get("set_uuid") and basis.get("target_set_uuid") == group["set_uuid"]
                values_ok = _number(option.get("load")) and _number(option.get("reps")) and option.get("load_unit") in _UNITS
                rule_ok = (bool(basis.get("rules")) and metric.get("data_status") == "valid" and option.get("strategy") in _STRATEGIES
                           and (metric.get("candidate_applicability") or {}).get("applicable") is True)
                if scope_ok and values_ok and rule_ok:
                    yield {"instance_id":action.get("instance_id", action.get("session_exercise_id")),
                           "exercise_id":action.get("exercise_id", action.get("catalog_id")),
                           "group_index":group_index,"option_index":option_index,"target_set_uuid":group["set_uuid"],
                           "target_version":action.get("target_version"),"source_set_id":basis.get("source_set_id"),
                           **_selected(option.get("confirmation") or {}, ("plan_scope",)),
                           **_selected(option, ("strategy","load","load_unit","reps","rir"))}


def existing_candidates(actions, *, include_plan_checks=False):
    """Index existing frozen work-option selectors without granting write access."""
    return [row | {"id": canonical_hash(row)} for row in _candidate_rows(actions, include_plan_checks=include_plan_checks)]


def _numeric_row(row, fields):
    return {field: row[field] for field in fields if _number(row.get(field))}


def _point_projection(row, *, actions, sessions, conditions, equipment, settings, protocols, rom, tracks,
                      allow_sensitive):
    condition = row.get("condition") or {}
    row_id = row.get("exercise_id")
    result = {"action": actions.get(row_id), "session": sessions.get(row.get("session_id")),
              "track": tracks.get(row.get("series_id")), "condition": conditions.get(_condition_signature(row)),
              "equipment": equipment.get(condition.get("equipment_instance_id")),
              "setting": settings.get(_section_identity(condition.get("settings"))),
              "protocol": protocols.get(_section_identity(condition.get("protocol"))),
              "range_of_motion": rom.get(_section_identity(condition.get("rom_protocol"))),
              "mode": _named_value(row.get("mode"), _ENDPOINTS),
              "phase": _named_value(row.get("phase"), ("in_period", "reference", "before_session")),
              "unit": _named_value(row.get("unit"), _UNITS),
              "load_unit": _named_value(row.get("load_unit"), _UNITS),
              "normalized_unit": _named_value(row.get("normalized_unit"), _UNITS),
              "quality": _named_value(row.get("quality"), _QUALITY),
              "comparable": row.get("comparison_eligible") is not False,
              **_numeric_row(row, ("relative_day","value","load","normalized_load",
                                   "rir","rpe","rest_seconds","exercise_position","set_position","prior_completed_work_sets"))}
    if result.get("load") == result.get("normalized_load") and result["load_unit"] == result["normalized_unit"]:
        result.pop("normalized_load", None)
        result.pop("normalized_unit", None)
    if _number((row.get("rir_interval") or {}).get("lower")) or _number((row.get("rir_interval") or {}).get("upper")):
        result["rir_interval"] = _numeric_row(row["rir_interval"], ("lower", "upper"))
    # Comparing aliases preserves differences in custom settings, protocol and
    # ROM without exporting labels that can contain names, notes or addresses.
    result["load_basis"] = _named_value(row.get("load_basis"), _BASIS)
    result["side"] = _named_value(condition.get("side"), ("left", "right", "bilateral", "both", "alternating"))
    if settings_values := _numeric_row(condition.get("settings") or {}, ("bench_angle", "seat_height", "grip_width")):
        result["known_setting_values"] = settings_values
    attribution = row.get("attribution") or {}
    result["attribution"] = _named_value(attribution.get("basis"),
                                          ("reviewed_anatomical_participation", "declared_training_target"))
    if type(attribution.get("priority")) is int and 1 <= attribution["priority"] <= 20:
        result["declared_goal_priority"] = attribution["priority"]
    if row.get("is_reference"):
        result["predeclared_reference"] = True
    if isinstance(row.get("sleep"), list):
        sleep_minutes = [sleep["minutes"] for sleep in row["sleep"] if _number(sleep.get("minutes"))][:3]
        if sleep_minutes:
            result["pre_session_sleep_minutes"] = sleep_minutes
    physiology = [_body_projection(record, allow_sensitive) for record in row.get("physiology") or ()]
    if observed := [value for value in physiology if value]:
        result["pre_session_body"] = observed
    if error := row.get("same_task_repeatability"):
        result["same_task_repeatability"] = {**_numeric_row(error, ("lower", "upper")),
                                             "unit": _named_value(error.get("unit"), _UNITS)}
    if allow_sensitive and type(row.get("pain_flag")) is bool:
        result["pain_flag"] = row["pain_flag"]
    return {key:value for key,value in result.items() if value is not None}


def _body_projection(row, allow_sensitive):
    metric = row.get("metric")
    if (row.get("local_only") or metric not in _BODY_METRICS
            or (metric in {"STATE-PAIN", "STATE-FATIGUE"} and not allow_sensitive)):
        return None
    number = _numeric_row(row, ("value", "baseline_median"))
    if "value" not in number:
        return None
    value = {"metric": metric, "unit": _BODY_METRICS[metric], **number}
    reference = row.get("personal_reference") or {}
    if reference.get("kind") == "prior_visible_recorded_days_same_source_protocol":
        value["personal_reference"] = {"kind": reference["kind"], **_numeric_row(reference, ("days", "median"))}
    return value


def _coverage(coverage):
    numeric = _numeric_row(coverage, ("candidate_tracks", "presented_tracks", "presented_points", "omitted_points"))
    return {**numeric, **{key:counts for key in ("across_window", "in_period", "reference")
                         if (counts := _numeric_row(coverage.get(key) or {}, _COUNTS))}}


def _shared_observations(points, fields):
    if len(points) < 2:
        return {}
    first = points[0]
    common = {key: first[key] for key in fields if key in first and all(point.get(key) == first[key] for point in points[1:])}
    for point in points:
        for key in common:
            del point[key]
    return common


def _share_observations(records, tracks):
    for track in tracks.values():
        if common := _shared_observations([records[alias] for alias in track["records"]], _FIELDS_TO_SHARE):
            track["common"] = common
    grouped_sessions = {}
    for point in records.values():
        if session := point.get("session"):
            grouped_sessions.setdefault(session, []).append(point)
    return {code: common for code, points in grouped_sessions.items()
            if (common := _shared_observations(points, _SESSION_FIELDS))}


def _actual_order(row):
    """Order by the real instant. Old dated fixtures only resolve different days."""
    if row.get("occurred_at"):
        return instant(row["occurred_at"])
    return instant((row.get("date") or "0001-01-01") + "T00:00:00+00:00")


def _track_projection(row, exercises, point_ids, records, originals):
    members = [point_ids[point] for point in row["point_ids"] if point in point_ids]
    timed = [ref for ref in members if _number(records[ref].get("relative_day"))]
    chronological = sorted(timed, key=lambda ref: _actual_order(originals[ref]))
    timeline = [[ref, *(records[ref].get(field) for field in _TIMELINE_FIELDS)] for ref in chronological]
    scope = {"records":members, "exercise":exercises.get(row.get("exercise_id")),
             "coverage":_numeric_row(row.get("coverage") or {}, _COUNTS), "timeline":timeline}
    if row.get("omitted_points") != 0 or len(set(members)) != len(row["point_ids"]):
        scope["segments"] = {label:_numeric_row(values, ("first_day", "last_day", "first", "last", "min", "max", "days"))
                             for label, values in row.get("segments", {}).items() if label in _PHASES}
    return scope


def _remove_repeated_timeline_fields(tracks, records):
    for alias, track in tracks.items():
        timeline = track["timeline"]
        if {row[0] for row in timeline} == set(track["records"]):
            del track["records"]
        for ref, *values in timeline:
            record = records[ref]
            if record.get("track") != alias:
                continue
            if record.get("action") == track.get("exercise"):
                record.pop("action", None)
            for field, value in zip(_TIMELINE_FIELDS, values, strict=True):
                if value is not None and record.get(field) == value:
                    del record[field]


def _recent_originals(records, kind):
    originals = {ref: row for ref, row in records.items() if row.get("record_kind") != "body"}
    if kind == "week":
        return [ref for ref, row in originals.items() if row.get("phase") == "in_period"]
    dated = {ref: row for ref, row in originals.items() if row.get("date")}
    current = {ref: row for ref, row in dated.items()
               if kind != "month" or row.get("phase") == "in_period"}
    # The last two calendar days of the *target* can omit the last actual
    # session of an earlier task. Keep the latest real instant of each track,
    # including tied or ineligible originals for the local limitation notice.
    latest = {}
    for row in current.values():
        key = row.get("series_id") or row.get("exercise_id")
        at = _actual_order(row)
        latest[key] = max(latest.get(key, at), at)
    return [ref for ref, row in current.items()
            if _actual_order(row) == latest[row.get("series_id") or row.get("exercise_id")]]


_MEASUREMENT_FIELDS = {"repetitions": "reps", "fixed_load_repetitions": "reps", "duration": "duration_s",
                       "duration_s": "duration_s", "hold_time": "duration_s", "distance": "distance_m",
                       "distance_m": "distance_m"}


def _allowed_action_fields(mode):
    measure = _MEASUREMENT_FIELDS.get(mode)
    return tuple(field for field in RECORD_FIELDS if not measure or field == measure or field not in _MEASUREMENT_FIELDS.values())


def _computed_projection(facts, point_ids, exercises, tracks, scope, allow_sensitive):
    """Export computed descriptors without free labels, local IDs or date strings."""
    zone = ZoneInfo(scope.get("timezone") or "UTC")
    cutoff_day = instant(scope["cutoff_time"]).astimezone(zone).date()
    scalar_keys = {"pattern", "status", "metric", "unit", "kind", "recent_direction"}
    structural_keys = {"coverage", "falls", "paired_falls", "recent_missing", "in_period", "reference", "body", "sleep", "physiology", "transitions", "pairs",
                       "decline_pairs", "support", "counterexamples", "missing", "trailing_decreases",
                       "median", "first", "last", "max", "min", "value", "before", "after", "delta",
                       "count", "n", "sessions", "days", "records", "set_position", "load", "load_unit",
                       "load_basis", "baseline_median", "minutes", "before_minutes", "after_minutes",
                       "known_before_training", "comparison_eligible", "independent_sessions", "paired_sessions",
                       "first_value", "last_value", "max_value", "changes", "decreases", "increases", "ties",
                       "from_ref", "to_ref", "record_ref", "record_refs", "max_refs", "tail", "id", "revision", "exercise_id",
                       "series_id", "date", "from_date", "to_date", "first_date", "last_date", "max_date",
                       "outcome_before", "outcome_after", "body_before", "body_after", "order_changed", "source_protocol",
                       "baseline", "personal_reference", "date_range", "latest_ref", "last_eligible_ref", "ambiguous_refs"}

    def project(value, key=None):
        if isinstance(value, dict):
            result = {}
            if value.get("local_only") or (not allow_sensitive and value.get("metric") in {"STATE-PAIN", "STATE-FATIGUE"}):
                return None
            for name, item in value.items():
                if name not in structural_keys | scalar_keys:
                    continue
                if name == "source_protocol":
                    result[name] = canonical_hash(item)
                    continue
                if isinstance(item, (list, tuple)):
                    if name == "physiology":
                        item = [row for row in item if not row.get("local_only") and
                                (allow_sensitive or row.get("metric") not in {"STATE-PAIN", "STATE-FATIGUE"})]
                    result[name + "_total"] = len(item)
                    # Preserve complete counts and both ends of every category,
                    # including contrary observations, without exporting all raw
                    # points again. Full sequences remain in frozen local facts.
                    if name not in {"physiology", "support", "counterexamples"} and len(item) > 4:
                        item = [*item[:2], *item[-2:]]
                rendered = project(item, name)
                if rendered is not None:
                    result[name] = rendered
            return result
        if isinstance(value, (list, tuple)):
            return [result for item in value if (result := project(item, key)) is not None]
        if type(value) is bool or _number(value):
            return value
        if not isinstance(value, str):
            return None
        if key in {"id", "from_ref", "to_ref", "record_ref", "record_refs", "max_refs", "latest_ref", "last_eligible_ref", "ambiguous_refs"}:
            return point_ids.get(value)
        if key == "exercise_id":
            return exercises.get(value)
        if key == "series_id":
            return tracks.get(value)
        if key and (key.endswith("date") or key in {"dates", "date_range"}):
            try:
                return (instant(value + "T00:00:00+00:00").date() - cutoff_day).days
            except ValueError:
                return None
        if key in scalar_keys | {"load_unit", "load_basis"} and re.fullmatch(r"[a-zA-Z_][a-zA-Z_ /-]{0,70}", value):
            return value
        return None

    return [project(row) for row in facts]


def _case_packet(case, allow_sensitive):
    rows = case.get("points") or []
    plans = case.get("plan") or []
    if not plans:
        # A historical action may be an observation target without becoming a
        # current plan. Keep that identity available for a non-prescriptive step.
        observed = {}
        for row in rows:
            observed[(row.get("exercise_id"), _condition_signature(row))] = {
                "exercise_id":row.get("exercise_id"), "exercise":row.get("exercise"),
                "condition":row.get("condition") or {}, "measurement_mode":row.get("mode"),
                "position":row.get("exercise_position"), "applicability":"observed_action_only"}
        plans = list(observed.values())
    exercises = _aliases((row.get("exercise_id") for row in (*rows, *plans)), "E")
    sessions = _aliases((row.get("session_id") for row in rows), "D")
    conditions = _aliases((_condition_signature(row) for row in (*rows, *plans)), "T")
    physical = [row.get("condition") or {} for row in (*rows, *plans)]
    equipment = _aliases((condition.get("equipment_instance_id") for condition in physical), "Q")
    settings = _aliases((_section_identity(condition.get("settings")) for condition in physical), "K")
    protocols = _aliases((_section_identity(condition.get("protocol")) for condition in physical), "H")
    rom = _aliases((_section_identity(condition.get("rom_protocol")) for condition in physical), "O")
    tracks = _aliases((row.get("series_id") for row in rows), "G")
    zone = ZoneInfo(case["scope"].get("timezone") or "UTC")
    same_day = Counter((row.get("series_id"), row.get("date")) for row in rows)
    records = {f"P{index}": {**row, "intraday_time": _actual_order(row).astimezone(zone).strftime("%H:%M:%S")}
               if row.get("occurred_at") and same_day[(row.get("series_id"), row.get("date"))] > 1 else row
               for index, row in enumerate(rows, 1)}
    observed_body = [{**row, "record_kind": "body"} for row in case.get("body", ())
                     if _body_projection(row, allow_sensitive) and row.get("record_refs")]
    body = {f"B{index}": row for index, row in enumerate(observed_body, 1)}
    action_rows = {f"A{index}": {**row, "requires_day_condition":case["scope"]["kind"] == "month"}
                   for index,row in enumerate(plans,1)}
    exercises_public, public_targets = _public_names()
    point_ids = {row["id"]:key for key,row in records.items()}
    action_options = {}
    for key, row in action_rows.items():
        condition = row.get("condition") or {}
        mode = _named_value(row.get("measurement_mode") or condition.get("measurement_mode"), _ENDPOINTS)
        action_options[key] = {"exercise":exercises.get(row.get("exercise_id")),
            "equipment":equipment.get(condition.get("equipment_instance_id")),
            "condition":conditions.get(_condition_signature(row)), "mode":mode,
            "result_field":_MEASUREMENT_FIELDS.get(mode),
            "applicability":_named_value(row.get("applicability"), ("included_in_current_plan", "observed_action_only")),
            **_numeric_row(row,("position",))}
        if row.get("applicability") == "included_in_current_plan":
            targets = row.get("targets") or {}
            action_options[key]["planned_sets"] = [
                {**_numeric_row(item, ("load_value", "reps_min", "reps_max", "reps", "rir", "rpe", "duration_s", "distance_m")),
                 **{field:value for field in ("load_unit", "load_basis")
                    if (value := _named_value(item.get(field), _UNITS if field == "load_unit" else _BASIS)) is not None}}
                for item in targets.get("sets", ()) if isinstance(item, dict)]
    numbered = {}
    if case["scope"]["kind"] == "pretraining":
        for row in case.get("candidates", ()):
            matching = next((key for key, plan in action_rows.items() if row.get("instance_id") is not None
                             and (plan.get("instance_id"),plan.get("exercise_id")) ==
                             (row.get("instance_id"),row.get("exercise_id"))), None)
            if matching and row.get("strategy") in _STRATEGIES and row.get("id"):
                numbered[f"C{len(numbered)+1}"] = (matching, row)
    prior = case.get("prior") or {}
    old_summary = None
    if prior.get("direction") in DIRECTIONS:
        old_summary = {"direction":prior["direction"], "confidence":_named_value(prior.get("confidence"), CONFIDENCE),
                       "entry":_named_value(prior.get("kind"), ("week", "month", "pretraining")),
                       "new_records":[point_ids[record] for record in prior.get("new_record_ids", ()) if record in point_ids]}
        withdrawn = prior.get("withdrawn_inputs")
        if type(withdrawn) is int and withdrawn > 0:
            old_summary["withdrawn_inputs"] = withdrawn
    domains = outcome_domain_ids() | set(_ENDPOINTS)
    wire_records = {key:_point_projection(row, actions=exercises, sessions=sessions, conditions=conditions,
                                         equipment=equipment, settings=settings, protocols=protocols, rom=rom,
                                         tracks=tracks, allow_sensitive=allow_sensitive)
                    for key,row in records.items()}
    wire_tracks = {tracks[row["id"]]: _track_projection(row, exercises, point_ids, wire_records, records)
                   for row in case.get("tracks", ()) if row.get("id") in tracks}
    shape = {
        "entry": case["scope"]["kind"],
        "timeline_scope": "per_track_actual_sessions",
        "relative_days_to_cutoff": _days_from_cutoff(case["scope"]),
        "target": public_targets.get(case["target_id"], "用户本次声明或经核对的训练目标"),
        "outcomes": [value for value in case.get("outcomes", ()) if isinstance(value, str)
                     and value in domains],
        "local_morphology": "not_measured",
        "outcome_semantics": "recorded_work_set_result_not_capacity_or_local_morphology",
        "coverage": _coverage(case.get("coverage") or {}),
        "priority_without_current": (case.get("attribution") or {}).get("priority_without_current") is True,
        "exercises": {alias:exercises_public.get(key, "动作代号") for key,alias in exercises.items()},
        "tracks": wire_tracks,
        "recent_originals": _recent_originals(records, case["scope"]["kind"]),
        "records": wire_records,
        "body": {key: _body_projection(row, allow_sensitive) for key, row in body.items()},
        "action_options": action_options,
        "numeric_options": {key:{"action":action,**_selected(row,("strategy","load","load_unit","reps","rir"))}
                            for key,(action,row) in numbered.items()},
        "prior_judgment": old_summary,
    }
    if case.get("descriptive_facts"):
        shape["computed_observations"] = _computed_projection(case["descriptive_facts"], point_ids, exercises,
                                                             tracks, case["scope"], allow_sensitive)
    focus = set(case.get("focus_exercise_ids") or ())
    if focus:
        shape["focus_actions"] = [alias for alias, row in action_rows.items() if row.get("exercise_id") in focus]
    if case["scope"]["kind"] == "month":
        descriptions = {row["series_id"]:row for row in case.get("descriptive_facts", ()) if row.get("series_id")}
        required_recent = []
        for action_ref, action in action_rows.items():
            findings = []
            for observation in case.get("observation_actions", ()):
                if observation.get("exercise_id") != action.get("exercise_id"):
                    continue
                plan_instance = (observation.get("plan") or {}).get("instance_id")
                if plan_instance and action.get("instance_id") and plan_instance != action["instance_id"]:
                    continue
                latest = point_ids.get((observation.get("baseline") or {}).get("id"))
                if latest is None:
                    continue
                fact = descriptions.get(observation.get("series_id"), {})
                segment = fact.get("in_period") or {}
                findings.append({"latest_original":latest, "set_position":observation.get("set_position"),
                    "pattern":segment.get("pattern"), "trailing_decreases":segment.get("trailing_decreases", 0),
                    "order_changed":observation.get("order_changed") is True})
                if action_ref in shape.get("focus_actions", ()) and latest in shape["recent_originals"]:
                    required_recent.append(latest)
            if findings:
                shape["action_options"][action_ref]["monthly_findings"] = findings
        if required_recent:
            shape["required_recent_originals"] = list(dict.fromkeys(required_recent))
    shape["condition_limits"] = {
        "actual_rest_unknown_records":sum(row.get("rest_seconds") is None for row in rows),
        "self_reported_effort_records":sum(row.get("rir") is not None for row in rows),
        "self_reported_rir_does_not_control_actual_effort":True,
        "equal_recorded_counts_do_not_establish_capacity_stability":True,
        "training_day_state_must_be_checked_later":case["scope"]["kind"] == "month"}
    if len(point_ids) != len(records):
        raise ValueError("duplicate_original_identity")
    if shared_sessions := _share_observations(shape["records"], shape["tracks"]):
        shape["sessions"] = shared_sessions
    _remove_repeated_timeline_fields(wire_tracks, wire_records)
    return shape, records | body, action_rows, numbered


def _source_packet(sources, outcomes):
    packet, aliases, supplied = {}, {}, []
    text_limit = 14500
    study_aliases = {}
    study_versions = {}
    for row in sources:
        if len(packet) >= 8 or not all(isinstance(row.get(key), str) and row[key] for key in
                                      ("text", "text_hash", "span_id", "source_version_id", "study_id", "grant_id")):
            continue
        if study_versions.get(row["study_id"], row["source_version_id"]) != row["source_version_id"]:
            continue
        body = row["text"]
        context = row.get("context") or []
        if isinstance(context, str):
            context = [context]
        context = [item for item in context if isinstance(item, str)]
        if (not body.strip() or sha256(body.encode()).hexdigest() != row["text_hash"]
                or len(body) + sum(map(len,context)) > text_limit or not row.get("claims")):
            continue
        rendered_claims = {}
        for claim in row["claims"]:
            applicable = (claim.get("scope") or {}).get("applicable_outcomes")
            if (not claim.get("claim_id") or not claim.get("claim_version") or not claim.get("topic")
                    or applicable and not set(applicable).intersection(outcomes)):
                continue
            key = f"M{len(aliases)+1}"
            binding = _selected(claim,("claim_id","claim_version","topic","role","scope"))
            aliases[key] = ({**_selected(row,("span_id","source_version_id","study_id","text_hash","title","locator",
                                            "section_path","export_allowed","display_allowed","source_id","grant_id",
                                            "destination","commercial","authors","source_url","license_id","license_url"))}
                            | {"claims":[binding],
                               "context_hash": canonical_hash(context)})
            rendered_claims[key] = _selected(claim,("proposition","topic","role","limitations"))
            if public_scope := {field:value for field, value in _selected(claim.get("scope") or {},
                                                 ("applicable_outcomes","requirements")).items() if value}:
                rendered_claims[key]["scope"] = public_scope
        if not rendered_claims:
            continue
        study = study_aliases.setdefault(row["study_id"], f"R{len(study_aliases)+1}")
        study_versions[row["study_id"]] = row["source_version_id"]
        passage = {"text":body, "method_claims":rendered_claims, "study":study}
        if context:
            passage["context"] = context
        packet[f"S{len(packet)+1}"] = passage
        supplied.append({**_selected(row,("span_id","source_version_id","study_id","source_id","text_hash","grant_id")),
                         "supplied_hash":canonical_hash([body,context]),
                         "method_aliases":list(rendered_claims)})
        text_limit -= len(body) + sum(map(len,context))
    by_claim = {}
    for key, ref in aliases.items():
        method = ref["claims"][0]
        identity = tuple(method.get(field) for field in ("claim_id","claim_version","topic","role"))
        by_claim.setdefault(identity, {})[ref["span_id"]] = key
    companions = {}
    for key, ref in aliases.items():
        method = ref["claims"][0]
        identity = tuple(method.get(field) for field in ("claim_id","claim_version","topic","role"))
        members = by_claim[identity]
        required = set((method.get("scope") or {}).get("required_span_ids") or [ref["span_id"]])
        if required <= set(members):
            companions[key] = sorted(members[span] for span in required)
    aliases = {key:row for key,row in aliases.items() if key in companions}
    for key, row in list(packet.items()):
        row["method_claims"] = {ref:method for ref,method in row["method_claims"].items() if ref in aliases}
        for ref, method in row["method_claims"].items():
            if len(companions[ref]) > 1:
                method["companion_methods"] = companions[ref]
        if not row["method_claims"]:
            del packet[key]
    retained = []
    for source in supplied:
        bindings = [aliases[key]["claims"][0] for key in source.pop("method_aliases") if key in aliases]
        if bindings:
            retained.append({**source, "claim_bindings":bindings})
    return packet, aliases, retained, companions


def _response_schema(packet, *, bounded=True):
    """Use the same fact contract in the standard structured transport."""
    from .muscle_selection_input import selection_schema

    schema = selection_schema(packet)
    schema["json_schema"]["name"] = "muscle_judgment"
    return schema


def _quoted_source(normalized, source_text):
    compact = "".join(normalized.split()).casefold()
    return len(compact) >= 30 and any(compact[i:i+30] in passage for passage in source_text
                                     for i in range(len(compact)-29))


def _has_fields(value, keys):
    return isinstance(value, dict) and set(value) == set(keys)


def _refs(value, known, *, required=False, limit=12):
    return (isinstance(value, list) and (not required or bool(value)) and len(value) <= limit
            and all(isinstance(ref, str) and ref in known for ref in value) and len(value) == len(set(value)))


def _text_errors(value, excerpts):
    if not isinstance(value, str) or not 3 <= len(value.strip()) <= 240:
        return ["text_length_or_type"]
    normalized = unicodedata.normalize("NFKC", value)
    numeric_text = _NONNUMERIC_ORDINAL.sub("", normalized)
    errors = []
    if _NUMBER.search(numeric_text):
        errors.append("unbound_number_date_or_alias_in_text")
    if _UNSAFE_TEXT.search(normalized) or any(unicodedata.category(char).startswith("C") for char in normalized):
        errors.append("unsafe_or_instruction_text")
    if _quoted_source(normalized, excerpts):
        errors.append("source_quotation_instead_of_case_explanation")
    stripped = normalized.rstrip("。！？.!? ")
    if re.search(r"(?:但是|并且|以及|因此|所以|由于|如果|例如|相比|相较|相对|而且|同时|但|与|和|或|且|的|为|从)$", stripped):
        errors.append("unfinished_clause")
    if any(normalized.count(left) != normalized.count(right) for left, right in (("(", ")"), ("（", "）"), ("“", "”"))):
        errors.append("unfinished_delimiter")
    for clause in re.split(r"[。，,；;！？!?]", normalized):
        negative = re.search(r"不能|不代表|不等于|不足以|尚未|无法|未能|不支持|不得|不应|没有证据", clause)
        if re.search(r"(?:恢复(?:正常|充分|完成)|睡眠质量(?:良好|正常)|排除.{0,8}努力(?:差异|波动|变化))", clause):
            if not negative:
                errors.append("unsupported_recovery_or_effort_claim")
        if not negative and re.search(r"能力(?:稳定|持平)|肌肉(?:增长|流失)|胸肌(?:退步|增长)|可归因于|"
                                      r"(?:因此|所以|表明|说明).{0,12}(?:能力(?:提升|提高|下降|波动)|恢复(?:良好|充分))|"
                                      r"确保.{0,8}(?:可比|比较.{0,3}有效)", clause):
            errors.append("record_description_upgraded_to_capacity_or_causality")
        if not negative and re.search(r"所有条件|条件(?:完全|均|都)(?:保持)?一致|排除.{0,12}条件(?:变化|影响|差异)", clause):
            if not re.search(r"已知|已记录", clause):
                errors.append("unknown_conditions_cannot_be_declared_controlled")
    return errors


def _text(value, excerpts):
    return not _text_errors(value, excerpts)


def _statement(row, records, methods, excerpts, *, require_records=True, require_methods=False):
    return (_has_fields(row, _STATEMENT) and _text(row["text"], excerpts)
            and _refs(row["records"], records, required=require_records)
            and _refs(row["sources"], methods, required=require_methods))


def _membership(rows, direction, scope):
    """Check scope and comparison coverage without choosing a direction."""
    by_track = {}
    all_actions = set()
    for row in rows:
        exercise = row.get("exercise_id")
        if exercise is None or row.get("comparison_eligible") is False:
            continue
        all_actions.add(exercise)
        if row.get("series_id") is not None and row.get("date"):
            by_track.setdefault((exercise, row["series_id"]), {}).setdefault(row["date"], []).append(row)
    scope_matches = ((scope == "single_action" and len(all_actions) == 1)
                     or (scope == "target_tasks" and len(all_actions) >= 2))
    if direction == "indeterminate":
        return scope == "insufficient" or scope_matches
    if not scope_matches:
        return False
    if direction != "stable":
        return any(len(days) >= 2 and len({row.get("session_id") for items in days.values() for row in items}) >= 2
                   for days in by_track.values())
    repeated = {key[0] for key, days in by_track.items() if _descriptively_stable(days)}
    return len(repeated) >= (2 if scope == "target_tasks" else 1)


def _descriptively_stable(days):
    # Use only repeated endpoints in a matched task. Neither equality in an
    # aggregate nor a generic retest paper creates personal error bounds.
    rows = [row for samples in days.values() for row in samples]
    if len(days) < 3 or len({row.get("session_id") for row in rows}) < 3 or not all(_number(row.get("value")) for row in rows):
        return False
    values = [row["value"] for row in rows]
    if len(set(values)) == 1:
        return True
    bounds = rows[0].get("same_task_repeatability") or {}
    lower, upper = bounds.get("lower"), bounds.get("upper")
    return (bool(bounds.get("fact_id")) and _number(lower) and _number(upper) and lower < 0 < upper
            and all(row.get("same_task_repeatability") == bounds and row.get("unit") == bounds.get("unit") for row in rows)
            and max(values) - min(values) <= min(-lower, upper))


def _change(value, prior, direction, confidence, records, methods, excerpts, new_aliases, *, scope, exercise_ids):
    if not valid_direction_change(value, prior, direction, confidence, scope=scope, exercise_ids=exercise_ids):
        return False
    return value is None or (
        _statement(value["statement"], records, methods, excerpts)
        and (not new_aliases or bool(new_aliases & set(value["statement"]["records"])))
    )


def _action(value, plans, candidates, excerpts):
    if not _has_fields(value, _SCHEMA["next_step"]):
        return False
    ref = value["action_ref"]
    if not isinstance(ref, str) or ref not in plans or value["kind"] not in ACTION_TYPES:
        return False
    if not all(_text(value[key], excerpts) for key in ("condition","would_support","would_weaken")):
        return False
    if any(value[key].strip("。 ") in _STUB_STEP_TEXT for key in ("condition", "would_support", "would_weaken")):
        return False
    plan = plans[ref]
    if plan.get("applicability") == "observed_action_only" and value["kind"] != "record_missing_condition":
        return False
    if plan.get("requires_day_condition") and not re.search(
            r"当天|当日|练前|热身|疲劳|不适|状态|若|如果|计划允许", value["condition"]):
        return False
    effort_planned = any(item.get("rir") is not None or item.get("rpe") is not None
                         for item in (plan.get("targets") or {}).get("sets", ()) if isinstance(item, dict))
    if not effort_planned and re.search(r"(?:余力|RIR).{0,8}(?:保持相同|与历史一致|固定不变)|"
                                        r"(?:保持|固定|相同).{0,6}(?:余力|RIR)", value["condition"], re.I):
        return False
    mode = plan.get("measurement_mode") or (plan.get("condition") or {}).get("measurement_mode")
    if not _refs(value["record"], _allowed_action_fields(mode), required=True, limit=5):
        return False
    measure = _MEASUREMENT_FIELDS.get(mode)
    if measure and value["kind"] in ("repeat_original_conditions", "review_existing_candidate") and measure not in value["record"]:
        return False
    candidate = value["candidate_ref"]
    if value["kind"] != "review_existing_candidate":
        return candidate is None
    return isinstance(candidate, str) and candidate in candidates and candidates[candidate][0] == ref


def _statement_items(response):
    yield "summary", response["summary"]
    for field in ("support", "counterevidence", "context_evidence"):
        for index, row in enumerate(response[field]):
            yield f"{field}[{index}]", row
    if response.get("body_explanation") is not None:
        yield "body_explanation", response["body_explanation"]
    for key in ("recent", "transition", "sensitivity"):
        if response[key] is not None:
            yield key, response[key]
    if response["change"] is not None:
        yield "change.statement", response["change"]["statement"]


def _statements(response):
    yield from (row for _, row in _statement_items(response))


def _recent_matches(value, records, kind):
    current = set(_recent_originals(records, kind))
    if value is None:
        return kind != "week" or not current
    references = {ref for ref in value["records"] if records[ref].get("record_kind") != "body"}
    if not references & current:
        return False
    return kind == "pretraining" or references <= current


def _validation(response, *, records, sources, actions, candidates, prior, excerpts, companions, kind, new_aliases,
                focus_actions=()):
    if not _has_fields(response, _SCHEMA):
        return None
    direction, confidence, scope = (response[field] for field in ("direction","confidence","judgment_scope"))
    if direction not in DIRECTIONS or confidence not in CONFIDENCE or scope not in JUDGMENT_SCOPES:
        return None
    if direction == "indeterminate" and confidence == "strong":
        return None
    methods = response["methods"]
    if not isinstance(methods, list) or not 1 <= len(methods) <= 5 or not all(
            _has_fields(row,("source","text")) and isinstance(row["source"],str)
            and row["source"] in sources and _text(row["text"], excerpts) for row in methods):
        return None
    methods_used = {row["source"] for row in methods}
    if len(methods_used) != len(methods):
        return None
    for field in ("support", "counterevidence", "context_evidence"):
        batch = response[field]
        if not isinstance(batch, list) or len(batch) > 4 or not all(
                _statement(row, records, methods_used, excerpts) for row in batch):
            return None
    if any(row in response["support"] for row in response["counterevidence"]):
        return None
    body = response["body_explanation"]
    if not _statement(body, records, methods_used, excerpts):
        return None
    paired = {ref for ref, row in records.items() if row.get("sleep") or row.get("physiology")}
    if paired and not paired & set(body["records"]):
        return None
    for field in ("recent", "transition"):
        if response[field] is not None and not _statement(response[field], records, methods_used, excerpts):
            return None
    if not _recent_matches(response["recent"], records, kind):
        return None
    if (not _statement(response["summary"], records, methods_used, excerpts, require_methods=True)
            or not any(records[ref].get("record_kind") != "body" for ref in response["summary"]["records"])):
        return None
    if not _statement(response["sensitivity"], records, methods_used, excerpts):
        return None
    decisive = {ref for statement in (response["summary"], *response["support"]) for ref in statement["records"]}
    exercises = {records[ref].get("exercise_id") for ref in decisive if records[ref].get("comparison_eligible")}
    if not (_change(response["change"], prior, direction, confidence, records, methods_used, excerpts, new_aliases,
                    scope=scope, exercise_ids=exercises)
            and _action(response["next_step"], actions, candidates, excerpts)):
        return None
    if focus_actions and response["next_step"]["action_ref"] not in focus_actions:
        return None
    if direction != "indeterminate" and not response["support"]:
        return None
    if not _membership((records[ref] for ref in decisive), direction, scope):
        return None
    statements = list(_statements(response))
    cited_methods = {ref for row in statements for ref in row["sources"]}
    if cited_methods != methods_used or any(
        not set(companions[ref]) <= set(row["sources"]) for row in statements for ref in row["sources"]
    ):
        return None
    refs = {ref for row in statements for ref in row["records"]}
    step = response["next_step"]
    result = dict(response)
    result["next_step"] = {**step, "exercise":actions[step["action_ref"]]}
    if response["recent"] is not None:
        result["recent_scope"] = {"week":"in_period", "month":"late_period", "pretraining":"before_session"}[kind]
    if step["candidate_ref"] is not None:
        result["next_step"]["candidate"] = candidates[step["candidate_ref"]][1]
    result["personal_refs"] = {key:row for key,row in records.items() if key in refs}
    result["source_refs"] = {key:row for key,row in sources.items() if key in cited_methods}
    return result


def _checked_selection(raw, *, choices, model_case, exception_weights, primary_options, records, methods,
                       actions, candidates, prior, excerpts, companions, kind, new_aliases, recent_aliases):
    from .muscle_selection import _KEYS, InvalidComparison, resolve_selection
    from .muscle_selection_diagnostics import (
        comparison_error,
        merge_selection_errors,
        selection_diagnostics,
    )

    valid, errors, conflict = None, [], None
    try:
        parsed = _read_response(raw)
    except (AttributeError, TypeError, ValueError, KeyError):
        return None, ["invalid_or_duplicate_key_json"], None
    if not _has_fields(parsed, _KEYS):
        return None, ["selection_fields_must_match_output_contract"], None
    try:
        valid = resolve_selection(parsed, choices=choices, comparisons=model_case["comparisons"],
            exception_weights=exception_weights, primary_options=primary_options,
            action_options=model_case["action_options"], observation_options=model_case["observation_options"],
            body_options=model_case["body_options"], focus_actions=model_case.get("focus_actions", ()),
            required_recent_aliases=set(model_case.get("required_recent_originals", ())),
            records=records, sources=methods, actions=actions, candidates=candidates, prior=prior,
            excerpts=excerpts, companions=companions, kind=kind, new_aliases=new_aliases,
            recent_aliases=recent_aliases)
    except InvalidComparison as exc:
        conflict = exc.receipt
        errors = [comparison_error(conflict, records)]
    except (AttributeError, TypeError, ValueError, KeyError) as exc:
        code = str(exc) if isinstance(exc, ValueError) and str(exc).startswith("selection_") else "selection_field_type_or_reference_mismatch"
        errors = [code]
    if valid is not None:
        return valid, [], None
    if not errors:
        errors = ["selected_direction_scope_or_observation_dependencies_do_not_match_supplied_options"]
    diagnostics, diagnosed_conflict = selection_diagnostics(parsed, choices=choices, model_case=model_case,
        exception_weights=exception_weights, primary_options=primary_options, records=records, methods=methods,
        actions=actions, candidates=candidates, prior=prior, excerpts=excerpts, companions=companions, kind=kind,
        new_aliases=new_aliases, recent_aliases=recent_aliases)
    return None, merge_selection_errors(errors, diagnostics), conflict or diagnosed_conflict


def unavailable_judgment(case, reason_code, audit=None):
    return {**_selected(case,("target_id","target_label","scope","coverage","attribution","outcomes","morphology","evidence_digest",
                              "descriptive_facts", "observation_actions", "focus_exercise_ids", "body_reference_facts")),
            "schema_version":VERSION, "status":"unavailable", "reason_code":reason_code, "audit":audit or {}}


def judgment_exportable(judgment):
    """Only a fully cleared published judgment can be reproduced in Markdown."""
    return bool(judgment.get("status") == "completed" and judgment.get("source_refs")
                and all(ref.get("export_allowed") is True for ref in judgment["source_refs"].values()))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # A configured endpoint is the authorization boundary.
        return None


def _wire_bytes(body):
    return json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _send(endpoint, config, body, timeout_seconds):
    request = Request(endpoint, data=_wire_bytes(body),
                      headers={"Authorization":"Bearer " + config.api_key, "Content-Type":"application/json"}, method="POST")
    handlers = [_NoRedirect()]
    try:
        if ip_address(urlsplit(endpoint).hostname).is_loopback:
            handlers.append(ProxyHandler({}))
    except ValueError:
        pass
    with build_opener(*handlers).open(request, timeout=timeout_seconds) as response:
        wire = response.read(180001)
    if len(wire) > 180000:
        raise ValueError("response_too_large")
    envelope = json.loads(wire)
    choice = envelope["choices"][0]
    return _Completion(choice["message"]["content"], choice.get("finish_reason"),
                       {key: value for key, value in (envelope.get("usage") or {}).items() if _number(value)})


def _read_response(raw):
    if isinstance(raw, dict):
        return raw

    def unique_pairs(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate_response_key")
        return result

    return json.loads(raw, object_pairs_hook=unique_pairs)


class MuscleJudgmentClient:
    """A separate task using the existing endpoint and immutable consent grant."""

    def __init__(self, config, *, transport=None, timeout_seconds=None):
        self.config = config
        self.endpoint = _endpoint(config.base_url)
        self.timeout_seconds = min(REQUEST_TIMEOUT, config.timeout_seconds if timeout_seconds is None else timeout_seconds)
        self._transport = transport or _send

    @classmethod
    def from_env(cls):
        config = AIConfig.from_env()
        return cls(config) if config else None

    @property
    def identity(self):
        selection = self.config.muscle_judgment_selection
        response_format = "json_schema:selection" if selection else self._standard_response_format()
        return {"endpoint_sha256":canonical_hash(self.endpoint), "model":self.config.model, "temperature":TEMPERATURE,
                "timeout_seconds":self.timeout_seconds, "prompt_version":PROMPT_VERSION,
                "allow_sensitive":self.config.allow_sensitive,
                "response_format":response_format}

    def _standard_response_format(self):
        return "json_schema:bounded" if self.config.muscle_judgment_schema else "json_object"

    def judge(self, case, sources, *, allow_network: NetworkPermission, still_current=lambda: True, timeout_seconds=None,
              budget=None):
        if not network_allowed(allow_network):
            return unavailable_judgment(case,"network_disabled")
        if (case.get("scope") or {}).get("kind") not in ("week", "month", "pretraining"):
            return unavailable_judgment(case, "invalid_input")
        if not case.get("points"):
            return unavailable_judgment(case,"insufficient_personal_records")
        coverage = case.get("coverage") or {}
        full = case.get("all_points")
        incomplete = (isinstance(full, list) and
                      {(row.get("id"), row.get("revision")) for row in full} !=
                      {(row.get("id"), row.get("revision")) for row in case["points"]})
        if incomplete or coverage.get("omitted_points", 0) > 0 or (
                coverage.get("candidate_tracks", 0) > coverage.get("presented_tracks", coverage.get("candidate_tracks", 0))):
            # Selection comparisons currently operate on their supplied raw
            # originals. A sampled series cannot authorize a continuous claim,
            # even if its endpoints look monotone. Keep all local observations
            # readable and withhold this optional explanation explicitly.
            return unavailable_judgment(case, "context_budget_exceeded", {
                "model_calls":0, "input_budget_reason":"complete_comparison_scope_exceeds_original_projection",
                "input_coverage":_coverage(coverage)})
        timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        if not _number(timeout) or timeout <= 0:
            return unavailable_judgment(case, "time_budget_exhausted")
        timeout = min(self.timeout_seconds, timeout)
        # Direct adapter calls retain a single-attempt contract. Issuance supplies
        # the one shared report budget, including its optional repair allowance.
        budget = budget or JudgmentBudget(timeout, max_repairs=0)
        try:
            source_packet, methods, supplied, companions = _source_packet(sources, set(case.get("outcomes") or ()))
            if not methods:
                return unavailable_judgment(case,"no_permitted_source")
            topics = {method["claims"][0]["topic"] for method in methods.values()}
            if "specificity" not in topics or len(topics) < 2 or len({row["study_id"] for row in methods.values()}) < 2:
                return unavailable_judgment(case, "insufficient_applicable_authorized_source_methods")
            facts, records, actions, candidates = _case_packet(case,self.config.allow_sensitive)
            from .muscle_selection_input import (
                selection_exception_weights,
                selection_packet,
                selection_primary_options,
                selection_prompt,
                selection_schema,
            )

            packet, choices = selection_packet(facts, source_packet, records)
            if not choices:
                return unavailable_judgment(case, "insufficient_personal_records")
            model_case = packet["case"]
            exception_weights = selection_exception_weights(model_case, topics)
            primary_options = selection_primary_options(model_case)
            prompt = selection_prompt(facts)
            structured = selection_schema(packet)
            schema = structured["json_schema"]["schema"]
            if self.config.muscle_judgment_selection:
                response_format = structured
            elif self.config.muscle_judgment_schema:
                response_format = structured
                response_format["json_schema"]["name"] = "muscle_judgment"
            else:
                response_format = {"type": "json_object"}
            token_limit = 1600
            compact = json.dumps(packet, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if len(compact.encode("utf-8")) > 75000:
                return unavailable_judgment(case,"context_budget_exceeded")
            parsed_endpoint = urlsplit(self.endpoint)
            if (parsed_endpoint.scheme not in {"http","https"} or not parsed_endpoint.hostname
                    or parsed_endpoint.username is not None or parsed_endpoint.query or parsed_endpoint.fragment):
                return unavailable_judgment(case,"model_configuration_invalid")
        except BodyProjectionExceeded as exc:
            return unavailable_judgment(case, "context_budget_exceeded", {"model_calls":0, "input_budget_reason":str(exc)})
        except (AttributeError,TypeError,ValueError,KeyError):
            return unavailable_judgment(case,"invalid_input")
        payload = {"model":self.config.model,"temperature":TEMPERATURE,"messages":[
            {"role":"system","content":prompt},{"role":"user","content":compact}],
            "response_format":response_format,"max_tokens":token_limit}
        audit = {"model":self.identity,"supplied_sources":supplied,"payload_sha256":canonical_hash(compact),"model_calls":0,
                 "timeout_seconds":timeout, "report_budget_seconds":budget.timeout_seconds, "attempts":[],
                 "generation_contract":"verified_comparison_and_body_context_selection"}
        audit["request_bytes"] = len(_wire_bytes(payload))
        if audit["request_bytes"] > 75000:
            return unavailable_judgment(case, "context_budget_exceeded", audit)
        if not network_allowed(still_current):
            return unavailable_judgment(case,"context_changed",audit)
        if not network_allowed(allow_network):
            return unavailable_judgment(case,"network_disabled",audit)
        excerpts = ["".join(unicodedata.normalize("NFKC",line).split()).casefold()
                    for row in source_packet.values() for line in (row["text"],*row.get("context", ()))]
        def validate(raw):
            valid, errors, conflict = _checked_selection(
                raw, choices=choices, model_case=model_case, exception_weights=exception_weights,
                primary_options=primary_options, records=records, methods=methods, actions=actions,
                candidates=candidates, prior=case.get("prior") or {}, excerpts=excerpts, companions=companions,
                kind=case["scope"]["kind"], new_aliases=set((facts.get("prior_judgment") or {}).get("new_records", ())),
                recent_aliases=set(facts["recent_originals"]))
            if valid is not None and not matches_selection(_read_response(raw), schema):
                return None, ["selection_not_in_offered_schema"], None
            return valid, errors, conflict

        if model_case["entry"] == "month":
            audit["contract_satisfiable"] = False
            for example in monthly_witnesses(schema, model_case, choices):
                if budget.remaining() <= 0:
                    return unavailable_judgment(case, "time_budget_exhausted", audit)
                if validate(example)[0] is not None:
                    audit["contract_satisfiable"] = True
                    break
            else:
                return unavailable_judgment(case, "selection_contract_unsatisfiable", audit)
        started = time.monotonic()
        repaired = False
        while True:
            remaining = min(timeout, budget.remaining())
            if remaining <= 0:
                return unavailable_judgment(case, "time_budget_exhausted", audit)
            if not network_allowed(allow_network):
                return unavailable_judgment(case, "network_disabled", audit)
            if not network_allowed(still_current):
                return unavailable_judgment(case, "context_changed", audit)
            attempt = {"kind":"repair" if repaired else "first", "timeout_seconds":remaining,
                       "request_sha256":canonical_hash(payload), "started_elapsed_ms":round((time.monotonic()-started)*1000, 2)}
            audit["attempts"].append(attempt)
            audit["model_calls"] += 1
            attempt_started = time.monotonic()
            raw, error, finish_reason = None, None, None
            try:
                completion = self._transport(self.endpoint, self.config, payload, remaining)
                if isinstance(completion, _Completion):
                    raw, finish_reason = completion.content, completion.finish_reason
                    attempt["usage"] = completion.usage
                else:
                    raw = completion
            except TimeoutError:
                error = "model_timeout"
            except URLError as exc:
                error = "model_timeout" if isinstance(exc.reason, TimeoutError) else "model_unreachable"
            except OSError:
                error = "model_unreachable"
            except (ValueError, IndexError, KeyError, TypeError):
                error = "model_response_invalid"
            attempt.update(response_raw=raw, finish_reason=finish_reason,
                           elapsed_ms=round((time.monotonic() - attempt_started) * 1000, 2))
            audit["model_elapsed_ms"] = round((time.monotonic() - started) * 1000, 2)
            audit["report_remaining_seconds"] = budget.remaining()
            audit["report_repairs_used"] = budget.repairs_used
            if not network_allowed(allow_network):
                return unavailable_judgment(case, "network_disabled", audit)
            if not network_allowed(still_current):
                return unavailable_judgment(case, "context_changed", audit)
            if budget.remaining() <= 0:
                attempt["error"] = error or "time_budget_exhausted"
                return unavailable_judgment(case, error or "time_budget_exhausted", audit)
            if error:
                attempt["error"] = error
                return unavailable_judgment(case, error, audit)
            valid, errors, conflict = validate(raw)
            if conflict:
                attempt["fact_conflict"] = conflict
                audit["fact_conflict"] = conflict
            if finish_reason in {"length", "content_filter"}:
                valid = None
                errors.append("completion_stopped_before_a_complete_answer")
            attempt["validation_errors"] = errors
            attempt["publication_valid"] = valid is not None
            if budget.remaining() <= 0:
                attempt["publication_valid"] = False
                attempt["error"] = "time_budget_exhausted"
                return unavailable_judgment(case, "time_budget_exhausted", audit)
            if valid is not None:
                break
            if repaired:
                return unavailable_judgment(case, "model_response_invalid", audit)
            try:
                raw_text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError):
                return unavailable_judgment(case, "model_response_invalid", audit)
            repair_payload = {**payload, "messages":[*payload["messages"], {"role":"assistant", "content":raw_text},
                {"role":"user", "content":json.dumps({"repair_errors":errors,
                 "instruction":"依据原始 case 和 sources 重写完整 JSON。逐项处理全部 repair_errors，重新核对 direction 与所选 primary/secondary pattern、judgment_scope、最新原组、转折引用顺序及行动依赖。保持原事实与来源，不按错误文本补造事实；方向和范围仍由你根据所选证据判断。"}, ensure_ascii=False)}]}
            if len(json.dumps(repair_payload, ensure_ascii=False, allow_nan=False).encode()) > 75000:
                audit["repair_withheld"] = "context_budget_exceeded"
                return unavailable_judgment(case, "context_budget_exceeded", audit)
            if not budget.take_repair():
                return unavailable_judgment(case, "model_response_invalid", audit)
            repaired = True
            audit["report_repairs_used"] = budget.repairs_used
            payload = repair_payload
        # Retain input membership independently of which rows the model cited.
        # New/revised facts on the next issuance can then be recognized exactly.
        valid["input_record_refs"] = {key: _selected(row, ("id", "revision", "source_event_id", "record_refs", "record_kind"))
                                      for key, row in records.items()}
        return {**unavailable_judgment(case,None,audit), **valid, "status":"completed"}
