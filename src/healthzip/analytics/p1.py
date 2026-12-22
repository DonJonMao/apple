"""Legacy view adapters for v1.3 observed facts; no readiness-to-load mapping."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.analytics.core import evidence_card
from healthzip.temporal import instant, session_day, sleep_nights, visible

ALGORITHM_VERSION = "p1-1.4.8"
DEFAULT_ZONE = "Asia/Shanghai"


def _day(value, timezone_name=DEFAULT_ZONE):
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        at = instant(value)
        return at.astimezone(ZoneInfo(timezone_name)).date() if at else None


def _observed_window(window):
    """Dates remain inclusive for old readers. Exact interval bounds are half open."""
    zone = ZoneInfo(window.timezone)
    first = instant(window.start).astimezone(zone)
    end = instant(window.end)
    cutoff = instant(window.cutoff_time)
    last = min(end - timedelta(microseconds=1), cutoff).astimezone(zone)
    return {"start": first.date().isoformat(), "end": last.date().isoformat(),
            "start_at": first.isoformat(), "end_at": end.astimezone(zone).isoformat(),
            "cutoff_time": window.cutoff_time, "timezone": window.timezone, "closure": "[start,end)"}


def _e1rm(weight, reps, **kwargs):
    from healthzip.science.formulas import e1rm
    return e1rm(weight, reps, **kwargs)["value"]


def _condition(row):
    # The domain service validates all physical conditions. Unknowns are never
    # wildcards; historic rows remain visible as separate unconfirmed records.
    key = row.get("condition_key") if row.get("comparability_status") == "user_confirmed" and not row.get("reason") else None
    return (str(row.get("exercise_name") or ""), str(row.get("equipment") or ""),
            str(row.get("variation") or ""), key or f"unknown:{row.get('id')}")


def _legacy_candidates(repo, start, end):
    # Day-only entries have no trustworthy revision clock. Keep them available
    # in the historic view, never grant comparability, volume or a confirmed set.
    filters = ["user_id='local'", "set_uuid IS NULL"]
    arguments = []
    if start:
        filters.append("(set_date>=? OR set_date NOT GLOB '????-??-??*')")
        arguments.append(start.isoformat())
    if end and end < date.max:
        filters.append("(set_date<? OR set_date NOT GLOB '????-??-??*')")
        arguments.append((end + timedelta(days=1)).isoformat())
    return repo.rows("SELECT * FROM strength_set WHERE " + " AND ".join(filters)
                     + " ORDER BY set_date, started_at, id", tuple(arguments))


def _legacy_rows(repo, candidates, start, end):
    selected = [row for row in candidates if not row["deleted_at"]
                and row["completion_state"] in (None, "completed") and (day := _day(row["set_date"]))
                and (not start or day >= start) and (not end or day <= end)]
    session_ids = sorted({row["session_id"] for row in selected if row["session_id"] is not None})
    sessions = {r["id"]: dict(r) for r in repo.rows(
        "SELECT * FROM strength_session WHERE user_id='local' AND id IN (SELECT value FROM json_each(?))",
        (json.dumps(session_ids),))} if session_ids else {}
    for row in selected:
        session = sessions.get(row["session_id"])
        if row["session_id"] is not None and (not session or session.get("deleted_at")):
            continue
        yield {**row, "date": _day(row["set_date"]).isoformat(), "session": session or {}, "volume_kg": None,
               "e1rm_kg": None, "warmup": bool(row["warmup"]) or row["set_type"] == "warmup",
               "reason": "legacy_execution_and_visibility_unknown"}


def _standalone_window(repo, start, end, timezone_name):
    """Replay current-user revisions for the independent calendar-day API."""
    from healthzip.science.contracts import Window, select_as_of
    from healthzip.science.semantics import flatten_record
    from healthzip.training.service import TrainingService

    service = TrainingService(repo, initialize=False)
    cutoff = datetime.now(timezone.utc).isoformat()
    zone = ZoneInfo(timezone_name)
    first = datetime.combine(start, datetime.min.time(), zone).isoformat() if start and start > date.min else "0001-01-01T00:00:00Z"
    last = datetime.combine(end + timedelta(days=1), datetime.min.time(), zone).isoformat() if end and end < date.max else "9999-12-31T23:59:59.999999Z"
    window = Window(first, last, cutoff, timezone_name)
    bounds = {"window_start": first, "window_end": last} if start and end else {}
    events = service.events_as_of(cutoff_time=cutoff, _replay_only=True, **bounds)
    records = service.history_as_of(cutoff_time=cutoff, _events=events, include_incomplete=True)
    rows = [{**row, "raw_id": row["id"], "id": f"strength_set:{row['set_uuid']}",
             "event_end": row.get("ended_at"), "record_kind": "strength_set"} for row in records
            if row.get("set_uuid")]
    selected, excluded = select_as_of([flatten_record(r) for r in rows], window)
    return {"window": window, "records": rows, "sessions": service.sessions_as_of(cutoff_time=cutoff, _events=events),
            "selected": selected, "excluded": excluded}


def _strength_rows(repo, start=None, end=None, window=None, pending=None, exclusions=None,
                   timezone_name=DEFAULT_ZONE, loads=None):
    from healthzip.science.strength import completed_work_parent_groups

    # Use the same revision-resolved inventory as STR-01. Only an independent
    # calendar lookup needs to nominate its own legacy and current records.
    columns = [c[1] for c in repo.conn.execute("PRAGMA table_info(strength_set)")]
    if window is None:
        window = _standalone_window(repo, start, end, timezone_name)
        legacy = _legacy_candidates(repo, start, end)
    else:
        legacy = ({**{k: r.get(k) for k in columns}, "id": r["raw_id"]}
                  for r in window["records"] if r["record_kind"] == "strength_set" and not r.get("set_uuid"))
    if loads is not None:
        from healthzip.science.state import session_loads

        loads.update((item["session_id"], item) for item in session_loads(window["sessions"], window["window"]))
    output = list(_legacy_rows(repo, legacy, start, end))
    session_columns = [c[1] for c in repo.conn.execute("PRAGMA table_info(strength_session)")]
    sessions = {s["id"]: {k: s.get(k) for k in session_columns} for s in window["sessions"]}
    reasons = {item["id"]: item["reason"] for item in window["excluded"]}
    completed = completed_work_parent_groups(window["selected"])
    parents = {r["_source_id"]: key[1] for key, (_, segments) in completed.items() for r in segments}
    for record in window["records"]:
        if not record.get("set_uuid"):
            continue
        key = record["id"]
        reason = reasons.get(key)
        if reason == "outside_window":
            continue
        if not reason and record.get("completion_state") != "completed":
            reason = "not_completed"
        if not reason and record.get("set_type") != "warmup" and key not in parents:
            reason = "incomplete_work_measurement" if record.get("set_type") == "work" else "non_work_set"
        if reason and reason != "unresolved_record_conflict":
            if exclusions is not None:
                exclusions.append({"id": key, "revision": record.get("revision"), "reason": reason})
            continue
        row = {k: record.get(k) for k in columns}
        day = _day(record["event_end"], timezone_name)
        row.update(id=record["raw_id"], date=day.isoformat() if day else record["set_date"],
                   session=sessions.get(record["session_id"], {}),
                   warmup=record.get("set_type") == "warmup", e1rm_kg=None, volume_kg=None)
        if row.get("parent_set_uuid") and key in parents:
            row["work_parent"] = parents[key]
        basis = row.get("load_basis")
        if (basis in {"external_total_kg", "dumbbells_total_kg", "single_implement_kg", "barbell_total", "external_total"}
                and row.get("reps") is not None and row.get("weight_kg") is not None):
            row["volume_kg"] = row["reps"] * row["weight_kg"]
        if reason:
            if pending is not None:
                pending.append({**row, "reason": reason})
            continue
        condition = record.get("condition") or json.loads(row.get("condition_json") or "{}")
        if condition.get("formula_domain") and not row["warmup"]:
            row["e1rm_kg"] = _e1rm(row.get("weight_kg"), row.get("reps"),
                load_basis=basis, domain=condition["formula_domain"])
        output.append(row)
    return sorted(output, key=lambda r: (r["date"], instant(r.get("ended_at")) or
                                         datetime.min.replace(tzinfo=timezone.utc), r["id"]))


def _session_quality(rows, zone=None, loads=None):
    groups = defaultdict(list)
    for row in rows:
        sid = row.get("session_id") or f"unknown:{row['id']}"
        groups[sid, bool(row.get("reason"))].append(row)
    result = []
    for (sid, unverified), vals in groups.items():
        work = [x for x in vals if not x["warmup"]]
        session = vals[0].get("session", {})
        rpe = [x["rpe"] for x in work if x.get("rpe") is not None]
        rir = [x["rir"] for x in work if x.get("rir") is not None]
        conditions = {_condition(x) for x in work}
        volumes = [x["volume_kg"] for x in work if x.get("volume_kg") is not None]
        volume = sum(volumes) if len(conditions) == 1 and len(volumes) == len(work) and work else None
        load = {} if unverified or loads is None else loads.get(sid, {})
        e1 = [x["e1rm_kg"] for x in work if x.get("e1rm_kg") is not None]
        counted = {x.get("work_parent") or x.get("set_uuid") or x["id"] for x in work}
        day = session_day(session, zone) if zone else None
        result.append({"date": day or vals[0]["date"], "session_id": sid,
            "started_at": session.get("started_at"), "sets": None if unverified else len(counted),
            "all_sets": len(vals),
            "source_set_ids": [x["id"] for x in work], "source_session_ids": [sid],
            "volume_kg": volume, "volume_unit": "kg·reps within one confirmed condition",
            "top_e1rm_kg": max(e1) if e1 and len(conditions) == 1 else None,
            "median_rpe": median(rpe) if rpe else None, "median_rir": median(rir) if rir else None,
            "duration_minutes": load.get("duration_minutes"), "session_rpe": load.get("session_rpe"),
            "session_rpe_load": load.get("AU"), "session_rpe_scale": load.get("recorded_scale"),
            "load_reasons": load.get("reason_codes", []),
            "load_method": "explicit_session_rpe" if load.get("AU") is not None else "not_recorded"})
    return result


def strength_quality(repo, start_date=None, end_date=None, *, timezone_name=DEFAULT_ZONE, _window=None):
    if _window is not None:
        observed = _observed_window(_window["window"])
        start_date, end_date, timezone_name = observed["start"], observed["end"], observed["timezone"]
    zone = ZoneInfo(timezone_name)
    pending, excluded, loads = [], [], {}
    rows = _strength_rows(repo, _day(start_date, timezone_name), _day(end_date, timezone_name),
                          _window, pending, excluded, timezone_name, loads)
    groups = defaultdict(list)
    for row in rows:
        if not row["warmup"]:
            groups[_condition(row)].append(row)
    series = []
    for key, vals in groups.items():
        sessions = _session_quality(vals, zone, loads)
        comparable = not key[3].startswith("unknown:")
        peers = Counter(row.get("weight_kg") for row in vals) if comparable else {}
        series.append({"exercise_name": key[0], "equipment": key[1], "variation": key[2],
            "condition_key": key[3], "comparability_status": "comparable" if comparable else "unknown",
            "exposures": len(sessions), "records": len(vals), "points": sessions,
            "e1rm_change_kg": None, "e1rm_slope_kg_per_exposure": None,
            "same_load_reps": [{"date": x["date"], "source_set_id": x["id"],
                "source_session_id": x.get("session_id"), "weight_kg": x.get("weight_kg"),
                "reps": x.get("reps"), "peer_sets": peers[x.get("weight_kg")] if comparable else None}
                for x in vals]})
    sessions = _session_quality(rows, zone, loads)
    confirmed = [s for s in sessions if s["sets"] is not None]
    legacy = [r for r in rows if r.get("reason")]
    excluded.extend({"id": f"strength_set:{r['id']}", "revision": r.get("revision"), "reason": r["reason"]}
                    for r in legacy)
    card = evidence_card("strength_quality_p1", "力量训练记录与可比条件",
        "provisional" if rows else "not_imported",
        f"记录 {len(sessions)} 次训练、{len(groups)} 个已确认或待确认的动作条件。",
        window=(start_date or (rows[0]["date"] if rows else None), end_date or (rows[-1]["date"] if rows else None)),
        facts=[{"metric": "strength_sessions", "value": len(confirmed) or None, "unit": "sessions"},
               {"metric": "work_sets", "value": sum(s["sets"] for s in confirmed) if confirmed else None, "unit": "sets"}],
        limitations=["未知口径的历史记录保留原值，不认定可比。", "组数和负荷×次数不代表机械功或肌肉刺激。", "三次记录不能证明个人统计推断有效。"],
        source_feature_ids=[f"strength_set:{x['id']}" for x in rows])
    card["algorithm_version"] = ALGORITHM_VERSION
    if _window is not None:
        card["window"] = observed
    if pending or legacy:
        card["status"] = "partial" if confirmed else "conflicted" if pending else "insufficient"
        gaps = []
        if pending:
            gaps.append(f"{len(pending)} 组有未解决的版本冲突，待核对")
        if legacy:
            gaps.append(f"{len(legacy)} 组历史记录缺少执行依据")
        known = f"已确认 {len(confirmed)} 场训练" if confirmed else "当前没有可确认的训练量"
        card["summary"] = "。".join([known, *gaps]) + "。"
        card["limitations"].append("待核和缺少执行依据的历史记录仅供核对，不计入已确认组数和训练量。")
    return {"card": card, "series": series, "sessions": sessions, "sets": rows,
            **({"pending": pending} if pending else {}), **({"exclusions": excluded} if excluded else {})}


def body_state(repo, start_date=None, end_date=None, *, cutoff_time=None, timezone_name=DEFAULT_ZONE, _window=None):
    start, end = _day(start_date, timezone_name), _day(end_date, timezone_name)
    zone = ZoneInfo(timezone_name)
    lookback = start - timedelta(days=28) if start else None
    if _window is not None:
        # The snapshot already includes the 28-day reference history. Keep
        # earlier days as support only, never observations before the window.
        window = _window["window"]
        first, last = instant(window.start), instant(window.end)
        cutoff_time = window.cutoff_time
        records, subjective = [], []
        for row in _window["records"]:
            if row["record_kind"] not in ("health_sample", "subjective_log"):
                continue
            at = instant(row["event_end"])
            if row.get("canonical_type") == "sleep_stage":
                # Join across the left boundary first. Only a completed
                # episode can be assigned to the observed window.
                records.append(row)
                continue
            if not at or at >= last or (at < first and at.astimezone(zone).date() >= start):
                continue
            target = records if row["record_kind"] == "health_sample" else subjective
            target.append({**row, "id": row["raw_id"]})
    elif cutoff_time:
        from healthzip.db.temporal_schema import samples_as_of
        bounds = {"window_start": datetime.combine(lookback, datetime.min.time(), zone).isoformat(),
                  "window_end": datetime.combine(end + timedelta(days=1), datetime.min.time(), zone).isoformat()} if lookback and end else {}
        records = samples_as_of(repo, cutoff_time, canonical_types=("resting_heart_rate_bpm", "hrv_sdnn_ms", "sleep_stage"), **bounds)
        subjective = samples_as_of(repo, cutoff_time, "subjective_log", **bounds)
    else:
        filters, args = "", []
        if lookback:
            filters += " AND local_date>=?"
            args.append((lookback-timedelta(days=1)).isoformat())
        if end:
            filters += " AND local_date<=?"
            args.append((end+timedelta(days=1)).isoformat())
        records = [dict(r) for r in repo.rows("SELECT * FROM health_sample WHERE record_status='active' "
                   "AND canonical_type IN ('resting_heart_rate_bpm','hrv_sdnn_ms','sleep_stage')"+filters, tuple(args))]
        subjective = [dict(r) for r in repo.rows("SELECT * FROM subjective_log WHERE 1=1"+filters.replace("local_date", "day"), tuple(args))]
    days = defaultdict(dict)
    for row in records:
        d = _day(row.get("end_utc") or row.get("local_date"), timezone_name)
        typ = row.get("canonical_type")
        if typ not in {"resting_heart_rate_bpm", "hrv_sdnn_ms"} or row.get("normalized_value") is None:
            continue
        if not d or (lookback and d < lookback) or (end and d > end) or (cutoff_time and not visible(row, cutoff_time)):
            continue
        item = days[d.isoformat()]
        item.setdefault(typ, []).append(row["normalized_value"])
        item.setdefault("_protocols", set()).add((row.get("source_name"), row.get("device"), row.get("source_version")))
        ref = f"health_sample:{row['id']}"
        item.setdefault("source_ids", []).append(ref)
        item.setdefault("metric_source_ids", {}).setdefault(typ, []).append(ref)
    nights = sleep_nights(records, lookback.isoformat() if lookback else None, end.isoformat() if end else None,
                          cutoff_time, zone=zone, observed=_window["window"] if _window is not None else None)
    for night in nights:
        item = days[night["date"]]
        item.setdefault("_sleep", []).append({k: night[k] for k in ("source", "source_ids", "sleep_hours")})
        item.setdefault("source_ids", []).extend(night["source_ids"])
    for row in subjective:
        d = _day(row.get("observed_at") or row.get("day"), timezone_name)
        if not d or (lookback and d < lookback) or (end and d > end):
            continue
        # Without a recorded actual observation time a day-only questionnaire
        # cannot be established as pre-session; keep it in retrospective views.
        if cutoff_time and not visible(row, cutoff_time, event_key="observed_at"):
            continue
        item = days[d.isoformat()]
        ref = f"subjective_log:{row['id']}"
        item.setdefault("source_ids", []).append(ref)
        for k in ("energy_level", "fatigue", "soreness", "stress", "sleep_quality", "pain_level"):
            if row.get(k) is not None:
                item[k] = row[k]
                item.setdefault("metric_source_ids", {})[k] = [ref]
    output = []
    for day, raw in sorted(days.items()):
        item = {k: median(v) if isinstance(v, list) and k != "source_ids" else v for k, v in raw.items() if not k.startswith("_")}
        item["date"] = day
        if sources := raw.get("_sleep"):
            item["sleep_sources"] = sources
            item["sleep_hours"] = sources[0]["sleep_hours"] if len(sources) == 1 else None
        item["protocol_status"] = "mixed_or_unknown" if len(raw.get("_protocols", set())) != 1 else "source_stream_only"
        prior = [x for x in output if 0 < (_day(day) - _day(x["date"])).days <= 28]
        for metric in ("sleep_hours", "fatigue", "soreness"):
            baseline = [x[metric] for x in prior if x.get(metric) is not None and
                        (metric != "sleep_hours" or (sources and x["sleep_sources"][0]["source"] == sources[0]["source"]))]
            if baseline and item.get(metric) is not None:
                item[metric + "_baseline"] = median(baseline)
                item[metric + "_deviation"] = item[metric] - median(baseline)
        output.append(item)
    return [x for x in output if not start or _day(x["date"]) >= start]


def body_state_strength(repo, start_date=None, end_date=None, *, timezone_name=DEFAULT_ZONE, _quality=None, _window=None):
    quality = strength_quality(repo, start_date, end_date, timezone_name=timezone_name) if _quality is None else _quality
    label = quality["card"]["window"]
    if _window is not None:
        start_date, end_date, timezone_name = label["start"], label["end"], label["timezone"]
    joins = []
    for session in quality["sessions"]:
        cutoff = instant(session.get("started_at")) if session["sets"] is not None else None
        state = None
        if cutoff:
            day = cutoff.astimezone(ZoneInfo(timezone_name)).date()
            states = body_state(repo, day - timedelta(days=1), day, cutoff_time=cutoff.isoformat(),
                                timezone_name=timezone_name)
            state = states[-1] if states else None
        joins.append({"date": session["date"], "session": session, "body_state": state,
                      "alignment": "available_before_session" if state else "missing_pre_session_data"})
    n = sum(x["body_state"] is not None for x in joins)
    card = evidence_card("body_state_strength_quality", "训练前可用身体记录",
        "provisional" if n else "insufficient", f"{n} 次训练有训练开始前已发生且本机已知的状态。",
        window=(start_date, end_date), facts=[{"metric": "joined_sessions", "value": n, "unit": "sessions"}],
        limitations=["缺少开始时间或历史可见时间的资料不能进入训练前分析。", "配对是观察，不是因果。"])
    card["algorithm_version"] = ALGORITHM_VERSION
    card["window"] = label
    if quality.get("pending"):
        card["limitations"].append(f"另有 {len(quality['pending'])} 组存在版本冲突，未用于训练前配对。")
    return {"card": card, "joins": joins, "paired_metrics": [],
            "body_state": body_state(repo, start_date, end_date, timezone_name=timezone_name, _window=_window),
            "sessions": quality["sessions"]}


def period_report(repo, period="week", anchor=None, *, timezone_name=DEFAULT_ZONE, _window=None):
    if _window is None:
        today = _day(anchor, timezone_name) or datetime.now(ZoneInfo(timezone_name)).date()
        start = today.replace(day=1) if period == "month" else today-timedelta(days=today.weekday())
        q = strength_quality(repo, str(start), str(today), timezone_name=timezone_name)
    else:
        q = strength_quality(repo, _window=_window)
        label = q["card"]["window"]
        start, today = _day(label["start"]), _day(label["end"])
    prior_end = start-timedelta(days=1)
    prior_start = prior_end.replace(day=1) if period == "month" else start-timedelta(days=7)
    assoc = body_state_strength(repo, str(start), str(today), timezone_name=timezone_name, _quality=q, _window=_window)
    confirmed = next(f["value"] for f in q["card"]["facts"] if f["metric"] == "strength_sessions")
    card = evidence_card(f"strength_report_{period}_{start}", "训练周期复盘", "provisional" if q["sessions"] else "insufficient",
        f"已过去时段记录 {len(q['sessions'])} 次训练；不同动作和负荷口径分别查看。",
        window=(start.isoformat(), today.isoformat()), facts=[{"metric": "sessions", "value": confirmed, "unit": "sessions"}],
        limitations=["当前周期可能未结束，不将部分周期与完整上期直接比较。", "跨动作不合成机械功、肌肉刺激或恢复分。"])
    card["algorithm_version"] = ALGORITHM_VERSION
    card["window"] = q["card"]["window"]
    if q.get("pending") or q["card"]["status"] == "partial":
        card.update(status=q["card"]["status"], summary=q["card"]["summary"])
    elif q["sessions"] and not confirmed:
        # Historic entries support a provisional inventory, not a numerical total.
        card["summary"] = q["card"]["summary"]
    return {"period": period, "start": str(start), "end": str(today), "card": card,
            "strength": q, "association": assoc, "comparison": {"previous_start": str(prior_start),
            "previous_end": str(prior_end), "volume_delta_kg": None},
            "recommendations": ["查看同条件原始记录与计划执行，缺失信息保持未知。"]}


def today_training_setup(repo, exercise_name, planned_weight_kg=None, planned_reps=None,
                         today=None, *, equipment=None, variation=None):
    day = _day(today) or date.today()
    rows = [x for x in _strength_rows(repo, None, day-timedelta(days=1))
            if x.get("exercise_name") == exercise_name and not x["warmup"]]
    card = evidence_card("today_training_setup", "今日计划与历史参考", "insufficient",
        "可查看上次原始记录；请确认器械、负荷口径和计划目标后查看可检验候选。",
        window=(str(day), str(day)),
        facts=[{"metric": "user_planned_weight", "value": planned_weight_kg, "unit": "kg"},
               {"metric": "user_planned_reps", "value": planned_reps, "unit": "reps"}],
        limitations=["身体状态不能换算成固定减重百分比。", "历史完成不保证今天完成，未知条件不视为匹配。"],
        source_feature_ids=[f"strength_set:{r['id']}" for r in rows])
    card["algorithm_version"] = ALGORITHM_VERSION
    return {"card": card, "exercise_name": exercise_name, "date": str(day),
            "candidate": None, "reason_codes": ["confirmed_plan_and_condition_required"],
            "recent_sets": rows, "state": None}


def weekly_report(repo, anchor=None, *, timezone_name=DEFAULT_ZONE):
    return period_report(repo, "week", anchor, timezone_name=timezone_name)


def monthly_report(repo, anchor=None, *, timezone_name=DEFAULT_ZONE):
    return period_report(repo, "month", anchor, timezone_name=timezone_name)


training_quality_analysis = strength_quality
