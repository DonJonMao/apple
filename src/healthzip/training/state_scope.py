"""Metric-specific questionnaire scopes and local pretraining decisions.

Display regions identify a recorded area. They do not establish a muscle's
participation. A muscle match requires an explicit target or a licensed mapping.
"""
import json
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from healthzip.science.contracts import finite, instant
from healthzip.state_log import ANCHORS, SCALE_VERSION

from .ontology import muscle_target_registry

VERSION = "training-state-scope-2"
_METRICS = {"STATE-PAIN": "pain", "STATE-FATIGUE": "fatigue", "STATE-SORENESS": "soreness"}
_SIDE_LABEL = {"left": "左", "right": "右", "both": "双侧"}
_SIDES = {**{side: side for side in _SIDE_LABEL}, "左": "left", "左侧": "left",
          "右": "right", "右侧": "right", "双侧": "both", "bilateral": "both"}


@lru_cache(maxsize=1)
def _catalog():
    seed = json.loads(Path(__file__).with_name("exercise_catalog_seed.json").read_text(encoding="utf-8"))
    regions = {row["id"]: row["label"] for row in seed["display_regions"]}
    targets = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    names = {**regions, **targets}
    # Expand an exact vocabulary once. Free text with any other words stays unresolved.
    aliases = {key: (key, None) for key in names}
    for key, label in names.items():
        for text in (label, label + "部") if key in regions and "/" not in label else (label,):
            aliases[text] = (key, None)
            for side, canonical in _SIDES.items():
                if not side.isascii():
                    aliases[side + text] = (key, canonical)
    return regions, names, aliases


def scope_labels():
    return dict(_catalog()[1])


def _scope(row, metric, *, shared=False):
    raw = {key: row.get(key) for key in ("muscle", "side", "location")}
    scope = {"raw_scope": raw, "muscle": None, "side": None, "location": None}
    if metric == "STATE-FATIGUE":
        return {**scope, "scope_kind": "overall"}
    if shared and metric == "STATE-PAIN":
        return {**scope, "scope_kind": "unresolved"}
    regions, _, aliases = _catalog()
    token = (raw["muscle"] or "").strip()
    if not token and raw["location"]:
        token = raw["location"].strip()
    known, inferred_side = aliases.get(token, (None, None))
    side = _SIDES.get(raw["side"])
    if ((raw["side"] and not side) or (side and inferred_side and side != inferred_side)
            or (token and not known)):
        return {**scope, "scope_kind": "unresolved"}
    return {**scope, "muscle": known, "side": side or inferred_side, "location": raw["location"],
            "scope_kind": "region" if known in regions else "target" if known else "unlocated"}


def _scope_key(scope):
    if scope["scope_kind"] == "unresolved":
        return ("unresolved", *scope["raw_scope"].values())
    return (scope["scope_kind"], scope["muscle"], scope["side"], scope["location"])


def latest_symptom_reports(records):
    """Keep tied observations; a later answer supersedes only the same scope."""
    latest = {}
    for row in records:
        if row.get("record_kind") != "subjective_log" or row.get("pain") is None or not row.get("observed_at"):
            continue
        key = (row.get("source_name"), _scope_key(_scope(row, "STATE-PAIN", shared=row.get("soreness") is not None)))
        previous = latest.get(key, [])
        if not previous or instant(row["observed_at"]) > instant(previous[0]["observed_at"]):
            latest[key] = [row]
        elif instant(row["observed_at"]) == instant(previous[0]["observed_at"]) and row not in previous:
            previous.append(row)
    return sorted([row for group in latest.values() for row in group], key=lambda row: str(row.get("id")))


def session_state_observations(body, cutoff_time, timezone_name, *, sources=()):
    """Project the latest visible local answers per metric and scope.

    Older categorical symptoms remain in the independent safety ledger.
    """
    cutoff = instant(cutoff_time)
    zone = ZoneInfo(timezone_name)
    latest = {}
    metrics = (body or {}).get("metrics") or {}
    originals = {r["id"]: r for r in sources}
    shared = {row.get("id") for row in ((metrics.get("STATE-SORENESS") or {}).get("value") or {}).get("observations", ())
              if isinstance(row, dict)}
    for metric_id in _METRICS:
        metric = metrics.get(metric_id) or {}
        value = metric.get("value")
        if not isinstance(value, dict):
            continue
        refs = set(metric.get("source_record_ids") or ())
        for row in value.get("observations") or ():
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in refs:
                continue
            if (not row["id"].startswith("subjective_log:") or row.get("quality") in ("invalid", "restricted")
                    or not row.get("observed_at") or not row.get("available_at")):
                continue
            try:
                at, visible = instant(row["observed_at"]), instant(row["available_at"])
            except (ValueError, TypeError, AttributeError):
                continue
            if at > cutoff or visible > cutoff or at.astimezone(zone).date() != cutoff.astimezone(zone).date():
                continue
            raw = row.get("value")
            label = None
            if metric_id == "STATE-PAIN":
                if raw not in ("reported", "denied", "unknown"):
                    continue
            else:
                number = finite(raw)
                if number is None or isinstance(raw, bool):
                    continue
                anchors = row.get("anchors")
                if isinstance(anchors, str):
                    try:
                        anchors = json.loads(anchors)
                    except ValueError:
                        anchors = None
                if row.get("scale_version") == SCALE_VERSION and anchors == ANCHORS and number in range(5):
                    label = ANCHORS[str(int(number))]
            if any(row.get(k) is not None and not isinstance(row[k], str) for k in ("muscle", "side", "location")):
                continue
            scope = _scope(row, metric_id, shared=row["id"] in shared)
            original = originals.get(row["id"], {})
            key = (metric_id, original.get("source_name"), _scope_key(scope))
            item = {"metric": metric_id, "value": raw, "unit": metric.get("unit"),
                    "record_refs": [row["id"]], "observed_at": row["observed_at"],
                    "available_at": row["available_at"], "source_revision_id": original.get("source_revision_id"),
                    "scale_version": row.get("scale_version"), "anchors": row.get("anchors"),
                    "movement_impact": row.get("movement_impact") if metric_id == "STATE-PAIN" else None,
                    "response_label": label, "local_only": True, **scope}
            if key not in latest or at > latest[key][0]:
                latest[key] = (at, [item])
            elif at == latest[key][0] and item not in latest[key][1]:
                latest[key][1].append(item)
    return sorted([item for _, group in latest.values() for item in group],
                  key=lambda item: (instant(item["observed_at"]), item["metric"], item["record_refs"]))


def visible_answers(repo, cutoff_time):
    from healthzip.db.temporal_schema import samples_as_of

    return [{**r, "id": "subjective_log:" + str(r["id"]), "record_kind": "subjective_log"}
            for r in samples_as_of(repo, cutoff_time, "subjective_log", include_revision_ids=True)
            if r.get("observed_at") and instant(r["observed_at"]) <= instant(cutoff_time)]


def visible_answer_versions(repo, cutoff_time):
    """Catch newly effective answers even without a write since issuance."""
    from healthzip.science.contracts import canonical_hash

    return canonical_hash(sorted((r["id"], r["source_revision_id"]) for r in visible_answers(repo, cutoff_time)
                                 if any(r.get(name) is not None for name in _METRICS.values())))


def action_scopes(repo, instance, goals, cutoff_time, knowledge_root, *, user_id="local"):
    """Use only the selected exercise's regions and explicit or approved targets."""
    from .anatomy import reusable_mapping
    from .service import TrainingService

    scopes = set(instance["exercise"].get("display_regions") or ())
    scopes.update((goals or {}).get("muscle_target_ids") or ())
    mapping = reusable_mapping(TrainingService(repo, user_id=user_id, initialize=False),
                               instance["condition"], cutoff_time, knowledge_root=knowledge_root)
    if mapping:
        scopes.update(row["target_id"] for row in mapping.get("participations", [mapping])
                      if row.get("participation_role") in ("direct", "indirect"))
    return sorted(scopes)


def _match(row, scopes, action_side):
    if row["scope_kind"] == "overall":
        return "matched"
    if action_side in ("left", "right") and row["side"] in ("left", "right") and row["side"] != action_side:
        return "other"
    if row["scope_kind"] == "unresolved":
        return "unresolved"
    if not row["muscle"] or row["muscle"] in scopes:
        return "matched"
    if row["scope_kind"] == "region" and set(scopes).intersection(_catalog()[0]):
        return "other"
    # Lack of a reviewed muscle mapping is not evidence of non-participation.
    return "unresolved"


def _label(item):
    return _SIDE_LABEL.get(item.get("side"), "") + _catalog()[1].get(item.get("muscle"), "")


def _body_checks(records, action_scopes, action_side=None):
    checks = []
    for row in latest_symptom_reports(records):
        scope = _scope(row, "STATE-PAIN", shared=row.get("soreness") is not None)
        match = _match(scope, action_scopes, action_side)
        if match == "other":
            continue
        known = match == "matched" and scope["scope_kind"] != "unlocated"
        denied = row["pain"] == "denied" and match == "matched"
        reported = row["pain"] == "reported" and known
        checks.append({"group": "body_self_report", "record_id": row["id"],
            "applicable": True if denied else False if reported else None,
            "reason_codes": [] if denied else ["latest_body_pain_report_requires_current_review"] if reported else
                            ["body_pain_scope_or_status_requires_clarification"],
            "scope_status": match, "observations": {**scope, **{k: row.get(k) for k in (
                "observed_at", "available_at", "pain", "movement_impact", "source_revision_id")}}})
    return checks


def session_applicability(observations, symptoms, action_scopes, *, action_side=None, instance_id=None):
    """One body decision per instance. Missing answers add no numeric gate."""
    checks = _body_checks(symptoms, action_scopes, action_side)
    rows = []
    limits, pending = [], []
    restricted = exhausted = False
    for obs in observations:
        match = _match(obs, action_scopes, action_side)
        if match == "other":
            continue
        row = {**obs, "scope_status": match}
        rows.append(row)
        metric, label = row["metric"], row.get("response_label")
        ref = row["record_refs"][0]
        location = _label(row)
        reason, applicable = None, None
        if metric == "STATE-PAIN":
            if row["value"] == "reported" and match == "matched" and row["muscle"]:
                restricted = True
                limits.append("已记录相关不适（" + location + "）")
                reason, applicable = "latest_body_pain_report_requires_current_review", False
            elif row["value"] != "denied" or match != "matched":
                pending.append((location + "不适待确认") if location else
                               "已记录不适，部位待确认" if row["value"] == "reported" else "不适状态待确认")
                reason = "body_pain_scope_or_status_requires_clarification"
            if any(c["record_id"] == ref for c in checks):
                continue
        elif metric == "STATE-FATIGUE":
            if label in ("明显", "很强"):
                exhausted = True
                limits.append("已记录" + label + "疲劳")
                reason, applicable = "fatigue_requires_current_review", False
            elif not label:
                pending.append("总体疲劳量表待确认")
                reason = "fatigue_scale_unknown"
        elif metric == "STATE-SORENESS" and label != "无":
            if not label or match != "matched" or not row["muscle"]:
                pending.append(location + ("酸痛" + label + "，部位待核对" if label else "酸痛量表待核对"))
                reason = "soreness_scope_or_scale_unknown"
            else:
                limits.append(location + "酸痛" + label)
        if reason:
            checks.append({"group": "body_self_report", "record_id": ref, "applicable": applicable,
                           "observations": row, "reason_codes": [reason]})
    current = {ref for row in rows for ref in row["record_refs"]}
    for check in checks:
        if check["record_id"] not in current and check["applicable"] is not True:
            pending.append("上次" + _label(check["observations"]) + "不适记录待核对")
    # A reported limitation (including scoped soreness) needs a current
    # check before a direct plan change. Silence alone is not a restriction.
    allowed = not limits and not pending and all(c["applicable"] is True for c in checks)
    pain = [r for r in rows if r["metric"] == "STATE-PAIN"]
    fatigue = [r for r in rows if r["metric"] == "STATE-FATIGUE"]
    status = "verify"
    if restricted:
        status = "restricted"
    elif exhausted:
        status = "fatigue"
    elif (allowed and not limits and pain and fatigue and all(r["value"] == "denied" for r in pain)
          and all(r["response_label"] == "无" for r in fatigue)):
        status = "conditional"
    return {"version": VERSION, "instance_id": instance_id, "status": status, "recordable": True,
            "action_side": action_side, "action_scopes": sorted(action_scopes),
            "candidate_permitted": allowed, "limitations": list(dict.fromkeys(limits)),
            "pending": list(dict.fromkeys(pending)), "checks": checks, "observations": rows,
            "record_refs": sorted(current | {c["record_id"] for c in checks})}
