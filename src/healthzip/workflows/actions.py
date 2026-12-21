"""Save actions and feedback. Keep the historical public reading API."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from healthzip.analytics.action_evidence import (
    EXECUTION,
    VERSION,
    _collect,
    _json,
    _metric_observations,
    actions_as_of,
    evaluate_action,
    proposed_definition,
)
from healthzip.analytics.action_evidence import (
    format_outcome_value as format_outcome_value,
)
from healthzip.analytics.action_evidence import (
    metric_outcome as metric_outcome,
)
from healthzip.analytics.action_evidence import (
    outcome_options as outcome_options,
)
from healthzip.analytics.action_evidence import (
    requires_updated_definition as requires_updated_definition,
)
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import canonical_hash, instant


def select_action(repo, question, action_text, review_due, *, source_filter=(), selected_at=None,
                  planned_start=None, primary=None, supersedes_action_id=None):
    if action_text not in question.get("steps", []):
        raise ValueError("请选择本次问题分析中给出的行动。")
    if "source_filter" in question:
        frozen_sources = sorted(question.get("source_filter") or [])
        if source_filter and sorted(source_filter) != frozen_sources:
            raise ValueError("行动来源须与这次保存的观察一致。")
        source_filter = frozen_sources
    now = instant(selected_at) if selected_at else datetime.now(timezone.utc)
    if instant(review_due) <= now:
        raise ValueError("复评时间须晚于行动选择时间。")
    if instant(question["window"]["end"]) > now:
        raise ValueError("行动依据不能含尚未发生的记录。")
    definition = proposed_definition(question, action_text, review_due, selected_at=now.isoformat(),
        planned_start=planned_start, primary=primary, source_filter=source_filter)
    if supersedes_action_id:
        original = repo.one("SELECT question_id FROM review_action WHERE action_id=? AND user_id='local'", (supersedes_action_id,))
        if not original or original[0] != question["id"]:
            raise ValueError("关联的原行动须属于当前工作区和同一问题。")
        definition["supersedes_action_id"] = supersedes_action_id
    definition["workspace"] = canonical_hash(str(repo.path.resolve()))
    baseline_cutoff = question["window"].get("cutoff_time", question["window"]["end"])
    definition["baseline_primary"] = _collect(repo, definition["primary"], question["window"], baseline_cutoff, source_filter)
    fields = sorted({r["metric"] for r in question.get("rows", []) if r.get("metric") in METRIC_CATALOG})
    if definition["primary"]["kind"] == "metric":
        fields = [f for f in fields if f != definition["primary"]["metric"]]
    definition["evidence_status"] = "attached" if definition["evidence"] else "no_reviewed_evidence_attached_product_observation_only"
    definition["baseline_secondary"] = [r for metric in fields for r in
        _metric_observations(repo, metric, question["window"], baseline_cutoff, source_filter)]
    definition["definition_id"] = "action-definition:" + canonical_hash(definition)
    # A retry of the same choice reuses its action. An explicit planned start is
    # part of the choice; the automatic wall-clock start is not a retry nonce.
    identity = canonical_hash({"workspace": definition["workspace"], "question": question,
        "text": action_text, "due": instant(review_due).isoformat(), "source_filter": sorted(source_filter),
        "primary": definition["primary"], "planned_start": planned_start,
        "supersedes_action_id": supersedes_action_id, "version": VERSION})
    with repo.transaction():
        repo.conn.execute("INSERT OR IGNORE INTO review_action(action_id,user_id,question_id,selected_at,review_due,action_text,baseline_json,source_filter_json,definition_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (identity, "local", question["id"], now.isoformat(), instant(review_due).isoformat(),
             action_text, _json(question), _json(sorted(source_filter)), _json(definition)))
    return identity


def list_actions(repo):
    result = []
    for action in actions_as_of(repo, datetime.now(timezone.utc), recent=True):
        feedback = action.pop("feedback") or {}
        result.append({**action, "feedback_at": feedback.get("recorded_at"),
                       **{key: feedback.get(key) for key in ("status", "notes", "result_json", "execution_json")}})
    return result


def followup(repo, action_id, *, cutoff_time=None):
    now = instant(cutoff_time) if cutoff_time else datetime.now(timezone.utc)
    action = next(actions_as_of(repo, now, action_id=action_id), None) if action_id else None
    if action is None:
        raise ValueError("所选行动在当前工作区不存在或截止时不可见。")
    baseline = json.loads(action["baseline_json"])
    from healthzip.analytics.body_questions import VERSION as question_version
    review = evaluate_action(repo, action, end=now, cutoff=now, version=question_version)
    current = {"id": action["question_id"], "title": "行动的主要结果复评", "observation": review["summary"],
               "rows": review["observations"], "window": review.get("followup_window"), "steps": [],
               "analysis_version": question_version} if review["status"] != "awaiting_observations" else None
    duration = instant(baseline["window"]["end"]) - instant(baseline["window"]["start"])
    return {"status": "partial" if review["status"] == "partial_window" else review["status"],
            "action_id": action_id, "baseline": baseline, "current": current, "review": review,
            "evaluation_id": review.get("evaluation_id"), "selected_at": action["selected_at"],
            "cutoff_time": now.isoformat(), "comparison_duration_days": duration / timedelta(days=1),
            "method_matches": review["method_matches"], "interpretation": review["limitation"]}


def save_feedback(repo, action_id, status, notes, result, *, event_id, actual_start=None,
                  actual_end=None, recorded_at=None):
    if status not in EXECUTION or status == "unreported":
        raise ValueError("请选择真实执行情况。")
    action = repo.one("SELECT baseline_json,selected_at FROM review_action WHERE action_id=? AND user_id='local'", (action_id,))
    if not action:
        raise ValueError("所选行动在当前工作区不存在。")
    if result and (result.get("baseline") != json.loads(action["baseline_json"]) or result.get("action_id", action_id) != action_id):
        raise ValueError("复评结果不属于本次行动保存的观察。")
    now = instant(recorded_at) if recorded_at else datetime.now(timezone.utc)
    if actual_end and not actual_start:
        raise ValueError("填写实际结束前，须先填写实际开始时间。")
    start = instant(actual_start) if actual_start else None
    stop = instant(actual_end) if actual_end else None
    if (start and (start < instant(action["selected_at"]) or start > now)) or (stop and (stop < start or stop > now)):
        raise ValueError("实际起止须按真实先后记录，不能早于行动选择或晚于反馈时点。")
    if status == "not_executed" and (start or stop):
        raise ValueError("未执行时不填写实际执行起止。")
    if result and result.get("cutoff_time") and instant(result["cutoff_time"]) > now:
        raise ValueError("复评观察截止不能晚于反馈时点。")
    execution = _json({"started_at": start.isoformat() if start else None, "ended_at": stop.isoformat() if stop else None,
                       "time_status": "reported" if start else "unknown", "source": "user_feedback"})
    serialized = _json(result) if result else None
    with repo.transaction(immediate=True):
        existing = repo.one("SELECT action_id,status,notes,result_json,execution_json FROM review_action_event WHERE event_id=?", (event_id,))
        if existing:
            if tuple(existing) != (action_id, status, notes, serialized, execution):
                raise ValueError("这次保存标识已用于不同反馈，请保留当前输入后重试。")
            return
        repo.conn.execute("INSERT INTO review_action_event(event_id,action_id,recorded_at,status,notes,result_json,execution_json) VALUES(?,?,?,?,?,?,?)",
            (event_id, action_id, now.isoformat(), status, notes, serialized, execution))
