"""A declared, descriptive sleep question over original comparable work sets.

No search over outcomes, sleep windows or cut points is performed. The lower
quartile of the existing preceding 28-local-day reference describes "shorter";
it is neither a clinical boundary nor a training decision rule.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.copying import isolated_copy
from healthzip.science.contracts import Window, canonical_hash, instant, result, source_payload
from healthzip.science.state import (
    ASLEEP,
    observed_sleep_episodes,
    period_statistics,
    seconds,
    sleep_intervals,
    stream_key,
    subtract_intervals,
)

from .body_metrics import _rows
from .sleep_selection import confirmation_time

VERSION = "pretraining-sleep-original-work-set-1.6"
RELATIONSHIP = "sleep_before_same_load_original_work_position_actual_repetitions"

# Eligibility limits for an implementation shortcut, never analysis limits.
_REFERENCE_NONE_TYPE = type(None)
_REFERENCE_COPY_MAX_DEPTH = 16
_REFERENCE_COPY_MAX_NODES = 4096
_REFERENCE_COPY_MAX_ENTRIES = 262144


def _reference_atomic_type(value_type):
    # Membership tests can invoke custom metaclass __hash__ or __eq__ hooks.
    return (value_type is str or value_type is int or value_type is float
            or value_type is bool or value_type is _REFERENCE_NONE_TYPE)


class _ReferenceCopyPlan:
    """Copy one private, unchanged prototype without revisiting its atoms."""

    __slots__ = ("prototype", "_nodes", "_edges")

    def __init__(self, prototype, nodes, edges):
        # Strong references prevent identity reuse for the lifetime of a build.
        self.prototype = prototype
        self._nodes = tuple(nodes)
        self._edges = tuple(edges)

    def copy(self):
        cloned = [node.copy() for node in self._nodes]
        for parent, slot, child in self._edges:
            cloned[parent][slot] = cloned[child]
        return cloned[0]


def _reference_copy_plan(prototype):
    """Certify exact containers without invoking any extension hooks.

    Every container edge is patched after all row-local nodes exist, preserving
    aliases and cycles. Shallow builtin copies retain atomic object identities,
    nonfinite numbers and dictionary order. Rejected graphs use isolated_copy
    from the original root, including its original traversal and exceptions.
    """
    if type(prototype) is not dict and type(prototype) is not list:
        return None
    nodes, edges, identities = [prototype], [], {id(prototype): 0}

    def entries(node):
        return iter(node.items()) if type(node) is dict else enumerate(node)

    stack = [(0, entries(prototype), 1)]
    entry_count = 0
    while stack:
        parent, iterator, depth = stack[-1]
        try:
            slot, item = next(iterator)
        except StopIteration:
            stack.pop()
            continue
        entry_count += 1
        if entry_count > _REFERENCE_COPY_MAX_ENTRIES:
            return None
        if type(nodes[parent]) is dict and not _reference_atomic_type(type(slot)):
            return None
        item_type = type(item)
        if _reference_atomic_type(item_type):
            continue
        if (item_type is not dict and item_type is not list) or depth >= _REFERENCE_COPY_MAX_DEPTH:
            return None
        identity = id(item)
        child = identities.get(identity)
        if child is None:
            if len(nodes) >= _REFERENCE_COPY_MAX_NODES:
                return None
            child = len(nodes)
            identities[identity] = child
            nodes.append(item)
            stack.append((child, entries(item), depth + 1))
        edges.append((parent, slot, child))
    return _ReferenceCopyPlan(prototype, nodes, edges)


class _ReferenceCopies:
    """Keep a reference prototype and its copy plan within one build only."""

    __slots__ = ("prototype", "_used", "_plan", "_freeze_owner", "_snapshot")

    def __init__(self, prototype):
        self.prototype, self._used, self._plan = prototype, False, None
        self._freeze_owner, self._snapshot = None, None

    def copy(self):
        if self._freeze_owner is not None:
            self._freeze_owner.require_active()
            if self._snapshot is not None:
                return self._snapshot
            if not self._used:
                # Certify before any possible extension hook can change the
                # original graph. Only an exact graph may share its first copy.
                self._plan = _reference_copy_plan(self.prototype) or False
                if self._plan:
                    self._used = True
                    self._snapshot = isolated_copy(self.prototype)
                    return self._snapshot
        if not self._used:
            self._used = True
            return isolated_copy(self.prototype)
        if self._plan is None:
            self._plan = _reference_copy_plan(self.prototype) or False
        return self._plan.copy() if self._plan else isolated_copy(self.prototype)


class _SleepReferenceFreeze:
    """Own detached snapshots until private report assembly and save finish.

    This explicit owner never affects ordinary or reentrant public builders.
    Only copies detached from episode/case fields may be shared internally.
    """

    __slots__ = ("_state", "_copies")

    def __init__(self):
        self._state, self._copies = "new", []

    def __enter__(self):
        if self._state != "new":
            raise RuntimeError("report_freeze_scope_not_new")
        self._state = "active"
        return self

    def require_active(self):
        if self._state != "active":
            raise RuntimeError("report_freeze_scope_required")

    def reference_copies(self, prototype):
        self.require_active()
        copies = _ReferenceCopies(prototype)
        copies._freeze_owner = self
        self._copies.append(copies)
        return copies

    def __exit__(self, *unused):
        for copies in self._copies:
            copies._freeze_owner = copies._snapshot = None
        self._copies.clear()
        self._state = "closed"


def _reference(episode, episodes, timezone_name, baseline_days):
    zone = ZoneInfo(timezone_name)
    end = instant(episode["event_end"]).astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=baseline_days)
    identity_known = bool(episode["protocol"][1] and episode["protocol"][2])
    selected = [e for e in episodes if identity_known and e.get("event_time_precision", "instant") == "instant"
        and e["protocol"] == episode["protocol"]
        and e["classification"] == episode["classification"]
        and (e["episode_complete"] is True if episode["classification"] == "main"
             else e["episode_complete"] == episode["episode_complete"])
        and start <= instant(e["event_end"]) < end
        and e["episode_id"] != episode["episode_id"]
        # The reference clock is the beginning of the evaluated wake day,
        # even when several nights arrived together just before publication.
        and e.get("available_at") and not e.get("historical_visibility_unknown")
        and instant(e["available_at"]) <= end
        and (not e.get("user_confirmation") or instant(confirmation_time(e["user_confirmation"])) <= end)]
    # One independent local wake date per source is the reference unit. An
    # ambiguous pair of main episodes is retained in the audit, not averaged.
    by_day = defaultdict(list)
    for e in selected:
        by_day[e["date"]].append(e)
    points = [{"date": day, "value": entries[0]["value"], "n": entries[0]["n"],
        "source_ids": entries[0]["source_record_ids"], "episode_id": entries[0]["episode_id"],
        "classification": entries[0]["classification"], "episode_complete": entries[0]["episode_complete"],
        "protocol": entries[0]["protocol"], "event_start": entries[0]["event_start"],
        "event_end": entries[0]["event_end"], "available_at": entries[0].get("available_at"),
        "source_revisions": entries[0].get("source_revisions", [])}
        for day, entries in by_day.items() if len(entries) == 1]
    bounds = {"start": start.isoformat(), "end": end.isoformat(), "timezone": timezone_name, "closure": "[start,end)"}
    summary = period_statistics(points, bounds, end.isoformat(), "min")
    quartiles = summary["quartiles"]
    position = ("shorter" if episode["value"] < quartiles[0] else
        "longer" if episode["value"] > quartiles[2] else "typical") if quartiles else "reference_unavailable"
    main_complete = episode["classification"] == "main" and episode["episode_complete"] is True
    if episode["classification"] == "main" and not main_complete:
        position = "incomplete_main" if episode["episode_complete"] is False else "completeness_unknown"
    comparable = main_complete or episode["classification"] != "main"
    return {**summary, "baseline_days": baseline_days, "position": position,
        "shorter_than_recorded_nights": sum(episode["value"] < point["value"] for point in points),
        "difference_from_median_minutes": episode["value"] - summary["value"] if comparable and summary["value"] is not None else None,
        "coverage_text": f"前{baseline_days}日：有效{summary['recorded_days']}日／{summary['window_days']}日",
        "comparison_scope": "complete_main_sleep" if main_complete else "observed_event_only" if comparable else "not_comparable",
        "full_reference_window_observed": summary["recorded_days"] == summary["window_days"],
        "excluded_ambiguous_dates": sorted(day for day, entries in by_day.items() if len(entries) > 1),
        "method": "preceding_local_days_same_sleep_definition_inclusive_quartiles",
        "classification_rule": "below_Q1_shorter_above_Q3_longer_otherwise_typical_descriptive_only",
        "reason_codes": [] if identity_known else ["sleep_device_or_protocol_unknown_reference_not_comparable"],
        "excludes_evaluated_episode_and_its_local_date": True}


def _sleep_observation_text(episode, training_started_at=None):
    minutes = f"{episode['value']:g}"
    if episode["classification"] == "main":
        if episode["episode_complete"] is True:
            return f"已确认完整主睡眠 {minutes} 分钟"
        confirmation = episode.get("user_confirmation")
        if confirmation:
            prefix = ("事后确认的主睡眠片段：" if training_started_at
                and instant(confirmation_time(confirmation)) > instant(training_started_at) else "用户确认的主睡眠片段：")
            return prefix + f"所选主睡眠记录到 {minutes} 分钟，整夜时长未知（用户声明）"
        text = f"该次主睡眠记录到 {minutes} 分钟，整夜时长未知"
        return text + ("（完整性未知）" if episode["episode_complete"] is None else "")
    return f"未分类睡眠事件记录到 {minutes} 分钟，未确认主睡眠"


def _summary(group):
    rows, buckets = group["rows"], group["groups"]
    n = len(rows)
    short, typical = buckets["shorter"], buckets["typical"]
    is_main = group.get("sleep_definition") == "main" and group.get("sleep_episode_complete") is True
    exposure_unit = "夜" if is_main else "个观测事件"
    exposure_count = group["distinct_sleep_events"]
    exposure_label = ("不同完整主睡眠夜" if is_main else "不同主睡眠片段（整夜时长未知）"
        if group.get("sleep_definition") == "main" else "不同未分类睡眠观测事件（未确认主睡眠）")
    prefix = f"{group['title']}：{group['candidate_session_count']} 个候选场次中，{n} 场配到训练前睡眠，来自 {exposure_count} 个{exposure_label}。"
    if not rows:
        return prefix + "逐场缺项与剔除原因保留；尚无可配对原值。"
    review_count = sum(bool(p.get("review_only")) for p in rows)
    if review_count:
        prefix += f"其中 {review_count} 场的记录或确认在练前不可用，仅供回看，不进入练前分组及共同变化统计。"
        rows = [p for p in rows if not p["review_only"]]
        if not rows:
            return prefix
    reps = [p["reps"] for p in rows]
    rirs = [p["rir"] for p in rows]
    load_text = f"{group['load']:g} {group['load_unit']}" if group["load"] is not None else "已记录自重口径"
    if group.get("load_basis") == "machine_setting" and group["load_unit"] == "level" and group["load"] is not None:
        load_text = f"第 {group['load']:g} 档"
    if len(set(reps)) == 1:
        prefix += f"这些场次都是 {load_text} × {reps[0]:g} 次"
        if all(v is not None for v in rirs) and len(set(rirs)) == 1:
            prefix += f"，记录的 RIR 都是 {rirs[0]:g}"
        prefix += "。"
        if short["session_count"]:
            exposure = "前夜完整主睡眠比本人同口径已记录参考短" if is_main else "训练前睡眠记录的时长比本人同口径已记录参考短"
            prefix += f"其中 {short['session_count']} 场{exposure}，这些场次也都做了 {reps[0]:g} 次。"
    labels = {"shorter": "相对较短组", "typical": "已记录参考四分位范围组",
        "longer": "高于已记录参考四分位范围组",
        "reference_unavailable": "个人参考不足组", "incomplete_main": "主睡眠记录不完整组",
        "completeness_unknown": "主睡眠完整性未知组"}
    for key, bucket in buckets.items():
        if bucket["session_count"]:
            prefix += (f"{labels[key]} {bucket['session_count']} 场／{bucket['distinct_sleep_events']} {exposure_unit}，"
                f"实际次数 {bucket['reps']} 次，中位数 {bucket['median_reps']:g} 次。")
    for row in rows:
        if row["classification"] in {"incomplete_main", "completeness_unknown"}:
            prefix += f"{row['date']} {row['sleep_observation_text']}；实际 {row['reps']:g} 次。"
        elif not row["reference"].get("full_reference_window_observed") and row["reference"]["recorded_days"]:
            reference = row["reference"]
            values = "、".join(f"{point['date']} {point['value']:g} 分钟" for point in reference["daily_points"])
            quartiles = reference.get("quartiles")
            if row["classification"] == "shorter" and quartiles:
                scope = "这两晚" if reference["recorded_days"] == 2 else f"这 {reference['recorded_days']} 晚"
                relation = (f"低于{scope}参考的下四分位数 {quartiles[0]:g} 分钟；"
                    f"短于 {reference['shorter_than_recorded_nights']}/{reference['recorded_days']} 晚；")
            else:
                relation = "对照"
            prefix += (f"{row['date']} {relation}已记录的 {reference['recorded_days']} 次参考（{values}）；"
                f"参考覆盖 {reference['recorded_days']}/{reference['window_days']} 天；{reference['coverage_text']}。")
    if short["session_count"] and typical["session_count"]:
        prefix += f"中位数差（较短−已记录参考范围）{group['median_difference']:+g} 次。"
    else:
        prefix += "逐场睡眠分钟、实际次数和个人参考差值见明细；没有两组齐备的次数差。"
    if group["counterexamples"]:
        prefix += "反例：" + "；".join(f"{p['date']} 睡眠相对较短（{p['sleep_minutes']:g} 分钟），仍完成 {p['reps']:g} 次" for p in group["counterexamples"]) + "。"
    coverage = list(dict.fromkeys(row["reference"]["coverage_text"] for row in rows))
    prefix += "个人同口径已记录参考覆盖：" + "；".join(coverage) + "。"
    return prefix + "这是这些记录的描述，不能把睡眠写成个人次数变化或停滞的原因。"


def _training_sleep_intervals(raw, lower, end, started, protocol, index):
    """Parse one request's source intervals once, then clip each 24 h view."""
    first = started - timedelta(hours=24)
    if first < lower or started > end:
        # Unusually long sessions may start outside the fetched observation
        # support. Preserve the original function's exact scope in that case.
        return sleep_intervals(raw, first, started, {"primary_sleep_stream": protocol}, include_awake=True)[0]
    if protocol not in index:
        index[protocol] = sleep_intervals(raw, lower, end, {"primary_sleep_stream": protocol}, include_awake=True)[0]
    return [{**item, "start": max(item["start"], first), "end": min(item["end"], started)}
            for item in index[protocol] if item["end"] > first and item["start"] < started]


def _sleep_total(intervals):
    asleep = [(i["start"], i["end"]) for i in intervals if i["stage"] in ASLEEP]
    awake = [(i["start"], i["end"]) for i in intervals if i["stage"] == "awake"]
    if not asleep:
        return None
    return seconds(subtract_intervals(asleep, awake)) / 60


def _sleep_window(repo, intervals, started, protocol, sources, history):
    """Resolve both clocks once per start/stream, including later corrections and deletions."""
    first = started - timedelta(hours=24)
    if started not in history:
        history[started] = _rows(repo, "health_sample", ["sleep_stage"], first, started,
                                 started.isoformat(), sources)
    known = [r for r in history[started] if stream_key(r) == protocol
             and "unknown" not in str(r.get("temporal_provenance", ""))]
    current = {i["row"]["id"]: i for i in intervals}
    previous = [current[r["id"]] for r in known if r["id"] in current and current[r["id"]]["row"] == r]
    if len(previous) != len(known):
        # The current cutoff need not contain a superseded interval.
        previous = sleep_intervals(known, first, started, {"primary_sleep_stream": protocol}, include_awake=True)[0]

    def revisions(items):
        return [{"record_ref": i["row"]["id"], "available_at": i["row"]["available_at"],
                 "revision_sha256": canonical_hash(source_payload(i["row"]))} for i in items]

    return {"sleep_24h_observed_minutes": _sleep_total(intervals),
            "sleep_24h_source_record_ids": sorted(current),
            "sleep_24h_observed_revisions": revisions(intervals),
            "sleep_24h_timing_unknown": any("unknown" in str(i["row"].get("temporal_provenance", ""))
                                            for i in intervals),
            "sleep_24h_known_minutes": _sleep_total(previous),
            "sleep_24h_known_revisions": revisions(previous)}


def _pretraining_episode_matches(episodes, started, cache):
    """Reuse pure time matching within one build, retaining episode order."""
    by_start = cache.setdefault("by_start", {})
    if started not in by_start:
        ended_at = cache.setdefault("episode_ends", [])
        lower = started - timedelta(hours=24)
        matches = []
        for index, episode in enumerate(episodes):
            # Preserve the original evaluation order, including malformed
            # legacy inputs that fail before a later episode is visited.
            if index == len(ended_at):
                ended_at.append(instant(episode["event_end"]))
            if lower < ended_at[index] <= started and episode["value"] > 0:
                matches.append(episode)
        by_start[started] = matches
    return by_start[started]


def build_sleep_strength(repo, strength, sessions=(), *, window_start, window_end, cutoff_time,
                         timezone_name="Asia/Shanghai", source_filter=(), baseline_days=28):
    """Return an ordinary MetricResult with explicit question and denominators.

    ``strength`` is the existing physical-condition/load/original-position
    series, as produced by multi_period.strength_facts. Each supplied point is
    clipped to this observation window; references are fetched independently.
    A report uses its own cutoff; an issued suggestion passes its issue time.
    """
    return _build_sleep_strength(repo, strength, sessions, window_start=window_start,
        window_end=window_end, cutoff_time=cutoff_time, timezone_name=timezone_name,
        source_filter=source_filter, baseline_days=baseline_days)


def _build_sleep_strength_for_freeze(repo, strength, sessions=(), *, _freeze_owner, **kwargs):
    _freeze_owner.require_active()
    return _build_sleep_strength(repo, strength, sessions, _freeze_owner=_freeze_owner, **kwargs)


def _build_sleep_strength(repo, strength, sessions=(), *, window_start, window_end, cutoff_time,
                          timezone_name="Asia/Shanghai", source_filter=(), baseline_days=28,
                          _freeze_owner=None):
    if isinstance(baseline_days, bool) or not isinstance(baseline_days, int) or baseline_days < 1:
        raise ValueError("positive_reference_days_required")
    start, end, cutoff = instant(window_start), instant(window_end), instant(cutoff_time)
    end = min(end, cutoff)
    window = Window(start.isoformat(), end.isoformat(), cutoff.isoformat(), timezone_name)
    zone = ZoneInfo(timezone_name)
    lower = start.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=baseline_days + 2)
    raw = _rows(repo, "health_sample", ["sleep_stage"], lower, end, cutoff.isoformat(), source_filter)
    sleep_window = Window(lower.isoformat(), end.isoformat(), cutoff.isoformat(), timezone_name)
    episodes = observed_sleep_episodes(raw, sleep_window)
    from .sleep_selection import saved_main_sleep_episodes
    episodes, declaration_audit = saved_main_sleep_episodes(repo, raw, sleep_window, episodes)
    session_map = {str(s["id"]): s for s in sessions}
    output, all_exclusions, candidate_refs, paired_refs = [], [], {}, {}
    sleep_by_start_and_protocol, reference_by_episode, interval_index = {}, {}, {}
    episode_matches, history = {}, {}
    for series in strength:
        if series.get("set_type") != "work" or series.get("measurement_mode", "repetitions") != "repetitions":
            continue
        candidates = [p for p in series.get("points", []) if p.get("occurred_at")
            and start <= instant(p["occurred_at"]) < end]
        if not candidates:
            continue
        # Training chronology is independent of whether a sleep exposure was
        # recorded. Stable sessions, rather than individual sets, define gaps.
        comparable_sessions = {}
        for point in series.get("points", []):
            at = (session_map.get(str(point["session_id"]), {}).get("started_at")
                or point.get("training_started_at"))
            if (series.get("condition_known") and point.get("comparison_eligible")
                    and point.get("value") is not None and at and instant(at) < end):
                item = comparable_sessions.setdefault(str(point["session_id"]), {
                    "session_id": point["session_id"], "training_started_at": at,
                    "date": point.get("date"), "record_refs": []})
                item["record_refs"].extend(point.get("record_refs") or [point["record_id"]])
        comparable_training = sorted(comparable_sessions.values(),
            key=lambda p: (instant(p["training_started_at"]), str(p["session_id"])))
        prior_training = {}
        for index, item in enumerate(comparable_training):
            previous = comparable_training[index - 1] if index else None
            prior_training[str(item["session_id"])] = {
                "previous_comparable_session_id": previous["session_id"] if previous else None,
                "previous_comparable_session_elapsed_hours": (
                    (instant(item["training_started_at"]) - instant(previous["training_started_at"])).total_seconds() / 3600
                    if previous else None)}
        streams, exclusions = defaultdict(list), []
        for point in candidates:
            refs = point.get("record_refs") or [point["record_id"]]
            for ref in refs:
                candidate_refs[str(ref)] = {"id": ref, "session_id": point["session_id"]}
            at = (session_map.get(str(point["session_id"]), {}).get("started_at")
                or point.get("training_started_at"))
            reason = ("physical_condition_or_original_position_not_uniquely_comparable"
                if not series.get("condition_known") or not point.get("comparison_eligible") else
                "actual_repetitions_missing" if point.get("value") is None else
                "training_start_unknown" if not at else None)
            if reason:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"), "reason": reason})
                continue
            started = instant(at)
            before = _pretraining_episode_matches(episodes, started, episode_matches)
            unknown_timing = [e for e in before if e.get("event_time_precision", "instant") != "instant"]
            if unknown_timing:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"),
                    "reason": "sleep_time_precision_unknown_direction_not_identifiable",
                    "episode_refs": [e["episode_id"] for e in unknown_timing]})
            before = [e for e in before if e.get("event_time_precision", "instant") == "instant"]
            by_protocol = defaultdict(list)
            for episode in before:
                by_protocol[tuple(episode["protocol"])].append(episode)
            if not before:
                exclusions.append({"record_refs": refs, "session_id": point["session_id"], "date": point.get("date"), "reason": "no_sleep_event_ended_in_pretraining_24_elapsed_hours"})
            for protocol, options in by_protocol.items():
                mains = [e for e in options if e.get("classification") == "main"]
                options = mains or [e for e in options if e.get("classification") != "nap"]
                if len(options) != 1:
                    exclusions.append({"record_refs": refs, "session_id": point["session_id"], "source_identity": list(protocol),
                        "reason": "multiple_or_no_main_sleep_events_no_unique_exposure", "episode_refs": [e["episode_id"] for e in options]})
                    continue
                episode = options[0]
                if id(episode) not in reference_by_episode:
                    # These private prototypes and their episode fields are
                    # read-only until return; only independent row copies escape.
                    prototype = _reference(episode, episodes, timezone_name, baseline_days)
                    reference_by_episode[id(episode)] = (_freeze_owner.reference_copies(prototype)
                        if _freeze_owner is not None else _ReferenceCopies(prototype))
                reference = reference_by_episode[id(episode)].copy()
                known = (instant(episode["available_at"]) <= started
                    if episode.get("available_at") and not episode.get("historical_visibility_unknown") else None)
                confirmation = episode.get("user_confirmation")
                confirmed_before = instant(confirmation_time(confirmation)) <= started if confirmation else None
                sleep_key = (started, protocol)
                if sleep_key not in sleep_by_start_and_protocol:
                    intervals = _training_sleep_intervals(raw, lower, end, started, protocol, interval_index)
                    sleep_by_start_and_protocol[sleep_key] = _sleep_window(
                        repo, intervals, started, protocol, source_filter, history)
                row = {"record_refs": refs, "source_record_id": point.get("source_record_id"),
                    "session_id": point["session_id"], "date": point.get("date"),
                    "training_started_at": at, "training_ended_at": session_map.get(str(point["session_id"]), {}).get("ended_at"),
                    "reps": point["value"], "rir": point.get("rir"), "rir_interval": point.get("rir_interval"),
                    "rpe": point.get("rpe"), "rpe_scale": point.get("rpe_scale"), "effort_protocol": point.get("effort_protocol"),
                    "physical_condition": point.get("physical_condition"), "revision": point.get("revision"),
                    "stop_reason": point.get("stop_reason"), "quality": point.get("quality"),
                    "recorded_load": point.get("recorded_load"), "recorded_unit": point.get("recorded_unit"),
                    "sleep_minutes": episode["value"], "sleep_unit": "min", "sleep_episode_id": episode["episode_id"],
                    "sleep_date": episode["date"], "sleep_start": episode["event_start"], "sleep_end": episode["event_end"],
                    "sleep_source_record_ids": episode["source_record_ids"], "sleep_source_revisions": episode.get("source_revisions", []),
                    "sleep_available_at": episode.get("available_at"), "known_before_training": known,
                    "sleep_declaration": confirmation,
                    "review_only": known is not True or confirmed_before is False,
                    "sleep_confirmation_known_before_training": confirmed_before,
                    **isolated_copy(sleep_by_start_and_protocol[sleep_key]),
                    "sleep_classification": episode["classification"], "sleep_episode_complete": episode["episode_complete"],
                    "sleep_protocol": episode["protocol"], "sleep_observation_text": _sleep_observation_text(episode, at),
                    "reference": reference, "classification": reference["position"],
                    "exercise_position": point.get("exercise_position"),
                    "prior_completed_work_sets": point.get("prior_completed_work_sets") if point.get("set_started_at") else None,
                    "prior_set_refs": point.get("prior_set_refs", []) if point.get("set_started_at") else [],
                    "rest_seconds": point.get("rest_seconds"),
                    "unrecorded_confounders": "unknown_not_assumed_absent",
                    **prior_training.get(str(point["session_id"]), {})}
                streams[(protocol, episode["classification"], episode["episode_complete"])].append(row)
                for ref in refs:
                    paired_refs[str(ref)] = {"id": ref, "session_id": point["session_id"]}
        all_exclusions.extend(exclusions)
        paired_sessions = {str(row["session_id"]): row for rows in streams.values() for row in rows}
        paired_order = sorted(paired_sessions.values(),
            key=lambda row: (instant(row["training_started_at"]), str(row["session_id"])))
        previous_pair = {}
        for index, row in enumerate(paired_order):
            previous_pair[str(row["session_id"])] = ((instant(row["training_started_at"])
                - instant(paired_order[index - 1]["training_started_at"])).total_seconds() / 3600 if index else None)
        # No exposure still produces a concrete per-series missingness record.
        for key, rows in (streams.items() if streams else [(None, [])]):
            rows.sort(key=lambda p: (instant(p["training_started_at"]), str(p["session_id"])))
            for row in rows:
                row["previous_sleep_paired_session_elapsed_hours"] = previous_pair[str(row["session_id"])]
            buckets = {}
            for label in ("shorter", "typical", "longer", "reference_unavailable", "incomplete_main", "completeness_unknown"):
                items = [p for p in rows if not p["review_only"] and p["classification"] == label]
                reps = [p["reps"] for p in items]
                buckets[label] = {"session_count": len({p["session_id"] for p in items}),
                    "distinct_sleep_nights": (len({p["sleep_episode_id"] for p in items if p["sleep_episode_complete"] is True})
                        if key and key[1] == "main" else None),
                    "distinct_sleep_events": len({p["sleep_episode_id"] for p in items}),
                    "reps": reps, "unit": "次", "median_reps": median(reps) if reps else None,
                    "dates": [p["date"] for p in items], "record_refs": [r for p in items for r in p["record_refs"]]}
            short, typical = buckets["shorter"], buckets["typical"]
            difference = short["median_reps"] - typical["median_reps"] if short["reps"] and typical["reps"] else None
            counter = [p for p in rows if not p["review_only"] and p["sleep_classification"] == "main"
                and p["sleep_episode_complete"] is True and p["classification"] == "shorter" and typical["median_reps"] is not None and p["reps"] >= typical["median_reps"]]
            support = [p for p in rows if not p["review_only"] and p["sleep_classification"] == "main"
                and p["sleep_episode_complete"] is True and p["classification"] == "shorter" and typical["median_reps"] is not None and p["reps"] < typical["median_reps"]]
            adjacent = [{"previous_session_id": a["session_id"], "session_id": b["session_id"],
                "previous_record_refs": a["record_refs"], "record_refs": b["record_refs"],
                "from_date": a["date"], "to_date": b["date"], "reps_difference": b["reps"] - a["reps"],
                "sleep_minutes_difference": b["sleep_minutes"] - a["sleep_minutes"],
                "independence": "overlapping_adjacent_descriptions_not_independent_experiments"}
                for a, b in zip(rows, rows[1:])
                if not a["review_only"] and not b["review_only"]
                and a["date"] != b["date"] and a["sleep_episode_id"] != b["sleep_episode_id"]
                and str(b["previous_comparable_session_id"]) == str(a["session_id"])]
            limits = ["固定前24实际小时召回；优先唯一已声明主睡眠，否则仅唯一未分类观测事件；小睡不替代主睡眠。",
                "个人参考是前28本地日同设备/协议/睡眠口径的有效日期；缺日不补零，四分位范围不是测量误差或个人目标。",
                "实际 RIR、动作位置、前序工作组和已知休息保留；未知疾病、饮酒和压力不填成无。",
                "尚无适用于该原组位实际次数结局的经核验个人关联推断方法，仅描述原值、分布和反例。"]
            if rows and len({p["reps"] for p in rows}) == 1:
                limits.append("实际次数无变异，不支持以睡眠解释个人次数停滞。")
            if rows and len({p["sleep_minutes"] for p in rows}) == 1:
                limits.append("配对睡眠时长无变异，不能估计随睡眠变化的次数差。")
            if any(p["known_before_training"] is not True for p in rows):
                limits.append("部分睡眠在训练前已发生但当时尚不可见或可见时间未知；只用于本截止的回顾。")
            if any(p["sleep_confirmation_known_before_training"] is False for p in rows):
                limits.append("主睡眠身份在训练后才明确保存；这是事后确认的主睡眠片段，不解释过去已签发的建议。")
            stale = [item for item in declaration_audit if not item["accepted"] and item["status"] == "confirmed"]
            if stale:
                limits.append("已保存主睡眠的来源版本已变化或当前来源不可用，需重新确认；未沿用失效声明。")
            if any(p["rir"] is None for p in rows):
                limits.append("RIR 缺失或只有边界时保留原协议，不能认定努力相同。")
            if any(p["sleep_classification"] == "main" and p["sleep_episode_complete"] is not True for p in rows):
                limits.append("主睡眠记录不完整或完整性未知，观测分钟不等于整夜时长；不参与完整夜分组、中位数差、支持或反例计数。")
            observed_conditions = {name: list(dict.fromkeys(p.get(name) for p in rows))
                for name in ("rir", "exercise_position", "prior_completed_work_sets", "rest_seconds")}
            if any(len([v for v in values if v is not None]) > 1 for values in observed_conditions.values()):
                limits.append("已记录努力、动作顺序、前序工作组或休息条件存在差别；分组次数差未调整这些差别，不能作个人解释。")
            group = {"series_id": series["series_id"], "relationship_id": RELATIONSHIP,
                "fact_id": canonical_hash([VERSION, series["series_id"], key, rows, exclusions]),
                "title": series["title"], "exercise": series["exercise"], "position": series["position"],
                "condition_key": series["condition_key"], "load": series["load"],
                "reference_protocol": series.get("protocol"),
                "load_unit": candidates[0].get("unit") or candidates[0].get("recorded_unit") or "未知单位",
                "load_basis": series["load_basis"], "sleep_source_identity": list(key[0]) if key else None,
                "sleep_definition": key[1] if key else None, "sleep_episode_complete": key[2] if key else None,
                "candidate_session_count": len({p["session_id"] for p in candidates}),
                "paired_session_count": len({p["session_id"] for p in rows}),
                "complete_main_sleep_count": len({p["sleep_episode_id"] for p in rows
                    if p["sleep_classification"] == "main" and p["sleep_episode_complete"] is True}),
                "partial_sleep_session_count": len({p["session_id"] for p in rows
                    if p["sleep_classification"] == "main" and p["sleep_episode_complete"] is False}),
                "completeness_unknown_session_count": len({p["session_id"] for p in rows
                    if p["sleep_episode_complete"] is None}),
                "distinct_sleep_nights": (len({p["sleep_episode_id"] for p in rows if p["sleep_episode_complete"] is True})
                    if key and key[1] == "main" else None),
                "distinct_sleep_events": len({p["sleep_episode_id"] for p in rows}),
                "rows": rows, "groups": buckets, "median_difference": difference, "difference_unit": "次",
                "support": support, "counterexamples": counter, "adjacent_changes": adjacent,
                "exclusions": exclusions, "comparable_training_sessions": comparable_training,
                "observed_conditions": observed_conditions,
                "limitations": limits, "status": "descriptive_only"}
            group["summary"] = _summary(group)
            output.append(group)
    contract = {"question_id": RELATIONSHIP, "exposure": "sleep_minutes_before_actual_training_start",
        "outcome": "actual_completed_repetitions_at_same_physical_condition_load_original_work_position",
        "direction": "sleep_event_end_before_training_start", "lookback_elapsed_hours": 24,
        "baseline_days": baseline_days, "reference_cutoff": "start_of_evaluated_sleep_local_wake_date",
        "visibility_cutoff": cutoff.isoformat(), "comparison_unit": "one_original_work_position_per_stable_session",
        "sleep_pairing_gap_scope": "any_retained_sleep_observation_in_this_comparable_training_series",
        "hypothesis": "descriptive_shorter_than_personal_Q1_vs_personal_IQR_repetitions_no_causal_estimation",
        "not_a_training_decision_rule": True}
    value = {"version": VERSION, "contract": contract, "groups": output,
        "summary": [g["summary"] for g in output], "exclusions": all_exclusions,
        "raw_sleep_records": raw, "sleep_episodes": episodes, "sleep_declaration_audit": declaration_audit}
    metric = result("STR-12", window, value=value, unit="次", evidence_status="descriptive",
        data_status="valid" if paired_refs else "insufficient", records=list(candidate_refs.values()),
        valid_n=len(paired_refs), total_n=len(candidate_refs), count_domain="unique_original_work_set_records",
        reasons=["descriptive_sleep_strength_no_personal_causal_or_prescriptive_inference"],
        parameter_set_id=VERSION, relationship_id=RELATIONSHIP, computed_at=cutoff.isoformat(),
        computed_at_semantics="deterministic_as_of_projection_timestamp_report_created_at_records_execution")
    metric["fact_id"] = canonical_hash([VERSION, window.as_dict(), cutoff.isoformat(), value])
    return metric
