"""Bind final calendar actions to their own evidence after local and safety review."""

from collections import defaultdict
from itertools import pairwise

from healthzip.analytics.report_observations import (
    exact_reserve,
    observation_anchor,
    owns_observation_anchor,
)
from healthzip.science.contracts import instant


def _require(ok, reason):
    if not ok:
        raise ValueError("monthly_action_" + reason)


def execution_windows(chain):
    """Only recorded rest has endpoints. Exact RIR can describe a longer trajectory."""
    if len(chain) < 2:
        return []
    left, right = chain[-2:]
    windows = []
    if all(p.get("rest_seconds") is not None for p in (left, right)) and any(
        left.get(k) != right.get(k) for k in ("rest_seconds", "rest_recorded_method")
    ):
        windows.append(("rest_seconds", chain[-2:]))
    start = 0
    if left["value"] == right["value"]:
        start = len(chain) - 2
        while start and chain[start - 1]["value"] == right["value"]:
            start -= 1
    effort = [exact_reserve(p) for p in chain[start:]]
    if None in effort or (len(effort) > 2 and len(set(effort[:-1])) == 1):
        effort = effort[-2:]
    if None not in effort and effort[-2] != effort[-1]:
        windows.append(("rir", chain[-len(effort) :]))
    return windows


def execution_value(field, points, *, inline_reminder=False):
    values = [p[field] for p in points]
    less = False
    details = dict(field=field, sequence=values)
    if field == "rest_seconds":
        labels = {"manual": "手记", "timer": "计时器", "stopwatch": "秒表"}
        methods = details["methods"] = [p.get("rest_recorded_method") for p in points]
        first, last = (labels.get(m, "实记") for m in methods)
        note = f"{first}休息 {values[0]:g}→{last if first != last else ''}{values[-1]:g} 秒"
    else:
        note = "自报余力 " + "→".join(f"{n:g}" for n in values) + " 次"
        left, right = points[-2:]
        less = (
            values[-1] < values[-2]
            and right["value"] > left["value"]
            and right["unit"] == "repetitions"
        )
        if less:
            note += "，次数增加，同时自报余力减少"
            if inline_reminder:
                note += "。下次核对相近努力程度下能否保持"
    return note, details, less


def _track(row, target, refs, points):
    return dict(
        series_id=row["series_id"],
        target_id=target,
        exercise_id=row["exercise_id"],
        position=row["position"],
        refs=list(refs),
        revisions=[points[u]["revision"] for u in refs],
        instances=[points[u]["session_exercise_id"] for u in refs],
        dates=[points[u]["date"] for u in refs],
    )


def _tail(row, points):
    # A descriptive change can include an unmeasured start, a break or a tie.
    # Such edges must not be promoted to a comparable execution segment.
    ids = row["recent_refs"]
    if not ids or ids[-1] != row["refs"][-1]:
        return []
    eligible = {tuple(pair) for pair in row["qualified_edges"]}
    start = len(ids) - 1
    while start and (ids[start - 1], ids[start]) in eligible:
        start -= 1
    return [points[u] for u in ids[start:]]


def execution_checks(rows, target, points):
    """Generate one address per quantity and position. The final reminder has no address."""
    parts = []
    effort = False
    for row in rows:
        chain = _tail(row, points)
        windows = execution_windows(chain)
        if not windows:
            continue
        details = []
        less = False
        for field, series in windows:
            note, values, less = execution_value(field, series)
            track = _track(row, target, [p["id"] for p in series], points)
            details.append(
                dict(
                    text=row["label"] + " · " + note + "。",
                    tracks=[track],
                    values=values,
                    kind=field,
                )
            )
        if any(p["kind"] == "rest_seconds" for p in details) or less:
            parts.extend(details)
            effort |= less
    if parts:
        reminder = (
            "下次核对相近努力程度和执行条件下能否保持。"
            if effort
            else "下次按相近的执行条件分别核对。"
        )
        parts.append(dict(text=reminder, tracks=[], kind="reminder"))
    return parts


def task_check_refs(item, points):
    """Next-session checks refer to the latest task, never a jump over another load."""
    visits = item["rows"]
    last = visits[-1]["refs"]
    earlier = visits[-2]["refs"] if len(visits) > 1 else []
    by_slot = {points[u]["set_position"]: u for u in earlier}
    selected = item.get("check_positions")
    result = []
    for uid in last:
        current = points[uid]
        slot = current["set_position"]
        if selected and slot not in selected:
            continue
        result.append(uid)
        prev = by_slot.get(slot)
        if prev and all(
            points[prev].get(k) == current.get(k)
            for k in ("condition", "load", "load_unit", "load_basis", "unit")
        ):
            result.append(prev)
    return result


def _ordinary(claim, scopes, points):
    tracks = []
    selected = claim["series_ids"]
    include = claim.get("check_refs")
    rows = [
        (scope["target_id"], r)
        for scope in scopes
        for r in scope["rows"]
        if r["series_id"] in selected
    ]
    if include is not None:
        order = {u: n for n, u in enumerate(include)}
        rows.sort(
            key=lambda pair: min(
                (order.get(u, len(order)) for u in pair[1]["refs"]), default=len(order)
            )
        )
    seen = set()
    for target, row in rows:
        refs = [
            u for u in reversed(row["refs"]) if u not in seen and (include is None or u in order)
        ]
        if refs:
            tracks.append(_track(row, target, refs, points))
            seen.update(refs)
    if include is not None:
        _require(seen == set(include), "choice_members")
    # Keep the requested subjects separate from resolved addresses until sealing.
    # A rewritten index and a rewritten track can agree while losing a subject.
    intent = dict(text=claim["text"], series_ids=list(selected))
    if include is not None:
        intent["check_refs"] = list(include)
    return [
        dict(
            intent=intent,
            text=claim["text"],
            kind=("task" if include is not None else "review") if tracks else "reminder",
            tracks=tracks,
        )
    ]


def _text(parts):
    return "".join(p["text"] for p in parts)


def references(parts):
    return list(dict.fromkeys(u for p in parts for tr in p["tracks"] for u in tr["refs"]))


def choose(brief, claims, scopes, points, *, local=False):
    """A candidate may replace another candidate, but never just its rendered wording."""
    chosen = next((c for c in reversed(claims) if c["role"] == "action"), None)
    parts = None
    if len(scopes) == 1:
        scope = scopes[0]
        guide = scope["guide"]
        if guide.get("execution_change"):
            parts = guide["checks"]
            brief["update"] = guide["change"]
        elif local and guide.get("check_series"):
            chosen = dict(text=guide["next"], series_ids=guide["check_series"])
            brief["update"] = guide["change"]
    if not parts:
        if chosen is None:
            chosen = dict(text=brief["action"], series_ids=[])
        parts = _ordinary(chosen, scopes, points)
    brief["action"] = _text(parts)
    if len(scopes) == 1:
        scope["checks"] = parts
        guide.pop("checks", None)
        guide.update(next=brief["action"], change=brief["update"])
    return parts


def _safety(alerts, points, text):
    tracks = []
    seen = set()
    for target, ids in alerts:
        if ids[0] in seen:
            continue
        seen.add(ids[0])
        p = points[ids[0]]
        row = dict(
            exercise_id=p["exercise_id"],
            position=p["set_position"],
            series_id=p.get("series_id") or p["session_exercise_id"],
        )
        track = _track(row, target, ids[:1], points)
        if ids[1:]:
            track["background"] = _track(row, target, ids[1:], points)
        tracks.append(track)
    return [dict(text=text, tracks=tracks, kind="safety")]


def _work_point(record):
    """Bind action and trajectory facts to the same task view used by the plot."""
    if "eligibility" not in record:
        return record
    eligibility = record["eligibility"]
    _require(
        record["comparison_scope"] == "pre_training"
        and record["comparison_eligible"] is eligibility["pre_training"] is False
        and eligibility["reason"] == "repeated_session_instance"
        and eligibility["reason"] in record["limitations"]
        and not record["sleep"] and not record.get("retrospective_sleep"),
        "exposure",
    )
    return {
        **record, "comparison_eligible": eligibility["work_set"], "comparison_scope": "work_set",
        "exposure_exclusion": eligibility["reason"],
        "limitations": [r for r in record["limitations"] if r != eligibility["reason"]],
    }


def _points(summary):
    return {
        r["id"]: _work_point(r)
        for k in ("records", "reference_records", "stopped_sets")
        for r in summary.get(k, ())
    }


def week_checks(brief, claims, scopes, points, evidence):
    """Weekly evidence preserves prior-week and last-visit windows from week_refs."""
    if len(scopes) == 1 and scopes[0]["guide"].get("checks"):
        return choose(brief, claims, scopes, points)

    parts = []
    for claim in claims:
        if claim["role"] != "action":
            continue
        tracks = []
        for sid in dict.fromkeys(claim["series_ids"]):
            entries = [e for e in evidence if e["series_id"] == sid and e["refs"]]
            chosen = [e for e in entries if e["role"] == "action"]
            for entry in chosen or [e for e in entries if e["role"] == "finding"]:
                ids = entry["refs"]
                point = points[ids[0]]
                row = dict(exercise_id=point["exercise_id"], position=point["set_position"], series_id=sid)
                tracks.append(_track(row, entry["target_id"], ids, points))
        parts.append(dict(kind="weekly" if tracks else "reminder", text=claim["text"], tracks=tracks))
    if not parts:
        parts = [dict(kind="reminder", text=brief["action"], tracks=[])]
    _require(_text(parts) == brief["action"], "week_selection")
    if len(scopes) == 1:
        scopes[0]["checks"] = parts
        scopes[0]["guide"].update(next=brief["action"], change=brief["update"])
    return parts


def _focuses(summary):
    """Freeze business questions from selected tasks, never from display indices."""
    selected = []
    questions = defaultdict(list)
    for action in summary["actions"]:
        anchor = observation_anchor(action)
        if not anchor:
            continue
        questions[action["target_id"], action["exercise_id"], action["set_position"],
                  anchor["id"], anchor["revision"]].append((action, anchor))
    for check in summary["next_checks"]:
        for track in check["tracks"]:
            for uid, revision in zip(track["refs"], track["revisions"], strict=True):
                key = track["target_id"], track["exercise_id"], track["position"], uid, revision
                for action, anchor in questions.get(key, ()):
                    selected.append(dict(kind=check["kind"], target_id=track["target_id"],
                                         condition_key=action["condition_key"], series_id=action["series_id"],
                                         anchor=anchor["id"], revision=anchor["revision"],
                                         role="restriction" if check["kind"] == "safety" else "observation",
                                         refs=track["refs"], revisions=track["revisions"]))
    return selected


def bind_checks(summary):
    """Safety wins before the single export of action indices for the signed brief."""
    graph = summary.get("graph") or {}
    scopes = graph.get("scopes", [])
    points = _points(summary)
    alerts = []
    brief = summary["brief"]
    for scope in scopes:
        group = [(scope["target_id"], a["refs"]) for a in scope.get("attempts", ()) if a["active"]]
        if group:
            alerts.extend(group)
            scope["checks"] = _safety(group, points, scope["guide"]["next"])
    alerts.extend((a["target_id"], a["refs"]) for a in summary.get("other_attempts", ()))
    if alerts:
        summary["next_checks"] = _safety(alerts, points, brief["action"])
        if len(scopes) == 1 and not summary.get("other_attempts"):
            scopes[0]["checks"] = summary["next_checks"]
            scopes[0]["guide"].update(next=brief["action"], change=brief["update"])
    if "next_checks" not in summary:
        summary["next_checks"] = [dict(text=brief["action"], tracks=[], kind="reminder")]
    summary["action_focus"] = _focuses(summary)
    for scope in scopes:
        if scope.get("brief"):
            scope["brief"]["action"] = _text(scope["checks"])
        # Keep the short graph context for trends. Clickable checks use their own addresses.
        if any(p["kind"] in {"rest_seconds", "rir", "safety"} for p in scope["checks"]):
            scope["action_refs"] = references(scope["checks"])
    if not references(summary["next_checks"]):
        return
    links = summary.setdefault("brief_links", dict(action=[], finding=[], body=[]))["action"]
    claims = summary.setdefault("brief_claims", [])
    evidence = summary["evidence"]
    _require(not links and not any(c["role"] == "action" for c in claims), "premature_binding")
    for part in summary["next_checks"]:
        if not part["tracks"]:
            continue
        indices = []
        for tr in part["tracks"]:
            ids = tr["refs"]
            indices.append(len(evidence))
            evidence.append(
                dict(
                    role="action",
                    target_id=tr["target_id"],
                    series_id=points[ids[0]].get("series_id") or tr["series_id"],
                    refs=list(ids),
                    text=part["text"],
                    claim_only=True,
                )
            )
        links.extend(indices)
        claims.append(
            dict(
                role="action",
                text=part["text"],
                evidence=indices,
                series_ids=[evidence[i]["series_id"] for i in indices],
            )
        )


def validate_checks(summary, points):
    """Check the selected range against its original series, without trusting the export."""
    graph = summary.get("graph") or {}
    scopes = graph.get("scopes", [])
    rows = {(s["target_id"], r["series_id"]): r for s in scopes for r in s["rows"]}

    def validate(parts, text, context):
        _require(_text(parts) == text, "text")
        for part in parts:
            field = part["kind"]
            if field in {"review", "task"}:
                _require(_ordinary(part["intent"], context, points) == [part], "selection")
            _require(bool(part["tracks"]) == (field != "reminder"), "unbound")
            for tr in part["tracks"]:
                ids = tr["refs"]
                _require(ids and all(uid in points for uid in ids), "member")
                values = [points[u] for u in ids]
                _require(all(p["exercise_id"] == tr["exercise_id"] for p in values), "exercise")
                _require(all(p["set_position"] == tr["position"] for p in values), "position")
                for k, attr in (
                    ("revisions", "revision"),
                    ("instances", "session_exercise_id"),
                    ("dates", "date"),
                ):
                    _require(tr[k] == [p[attr] for p in values], k)
                if field == "safety":
                    event = values[0]
                    _require(len(ids) == 1, "safety_source")
                    if background := tr.get("background"):
                        other = background["refs"]
                        _require(len(other) == 1 and other[0] in points, "background")
                        normal = points[other[0]]
                        _require(normal["comparison_eligible"]
                                 and normal["exercise_id"] == tr["exercise_id"]
                                 and normal["set_position"] == tr["position"]
                                 and background == _track(tr, tr["target_id"], other, points),
                                 "background_source")
                    if event.get("completion_state") == "aborted":
                        targets = event["target_ids"]
                        _require(tr["target_id"] in targets if len(targets) == 1 else
                                 tr["target_id"] is None or tr["target_id"] in targets, "attempt_target")
                    _require(
                        any(
                            a["active"] and a["refs"] == [*ids, *tr.get("background", {}).get("refs", ())]
                            for scope in context
                            if tr["target_id"] == scope["target_id"]
                            for a in scope.get("attempts", ())
                        )
                        or any(a["refs"] == ids and tr["target_id"] == a["target_id"]
                               for a in summary.get("other_attempts", ())),
                        "safety",
                    )
                    continue
                if field == "weekly":
                    _require(summary["period"] == "week", "weekly_context")
                    _require(any(
                        not e.get("claim_only") and e["role"] in {"finding", "action"}
                        and e["target_id"] == tr["target_id"]
                        and e["series_id"] == values[0]["series_id"]
                        and e["refs"] == ids for e in summary["evidence"]
                    ), "weekly_window")
                    continue
                row = rows.get((tr["target_id"], tr["series_id"]))
                _require(
                    row
                    and row["exercise_id"] == tr["exercise_id"]
                    and row["position"] == tr["position"]
                    and set(ids) <= set(row["refs"] + row["recent_refs"]),
                    "series",
                )
                if field in {"review", "task"}:
                    _require([u for u in reversed(row["refs"]) if u in set(ids)] == ids, "order")
                    continue
                _require(field in {"rest_seconds", "rir"} and len(part["tracks"]) == 1, "field")
                _require(any(tr["target_id"] == s["target_id"] for s in context), "target")
                endpoint = values[-1]
                side = (endpoint.get("condition") or {}).get("side")
                label = endpoint["display_exercise"] + {"left": " · 左侧", "right": " · 右侧"}.get(
                    side, ""
                )
                _require(row["label"] == label, "subject")
                chain = _tail(row, points)
                window = dict(execution_windows(chain)).get(field)
                _require(window and [p["id"] for p in window] == ids, "window")
                _require(
                    all(
                        [a, b] in row["qualified_edges"]
                        and instant(points[a]["occurred_at"]) < instant(points[b]["occurred_at"])
                        for a, b in pairwise(ids)
                    ),
                    "qualification",
                )
                note, data, _ = execution_value(field, values)
                _require(part["values"] == data, "values")
                _require(part["text"] == row["label"] + " · " + note + "。", "wording")

    parts = summary["next_checks"]
    validate(parts, summary["brief"]["action"], scopes)
    from .report_attempts import safety_action

    alerts = list(dict.fromkeys([
        *(a["refs"][0] for s in scopes for a in s.get("attempts", ()) if a["active"]),
        *(a["refs"][0] for a in summary.get("other_attempts", ())),
    ]))
    if alerts:
        _require(len(parts) == 1 and parts[0]["kind"] == "safety"
                 and references(parts) == alerts
                 and parts[0]["text"] == safety_action(points[u] for u in alerts), "safety_reading")
    _require(summary["action_focus"] == _focuses(summary), "focus")
    # Repeating the selection alone would accept a wrong restart and the
    # matching wrong index. Resolve selected questions against frozen rows.
    for action in summary["actions"]:
        anchor = observation_anchor(action)
        if not anchor:
            continue
        point = points.get(anchor["id"])
        # A historical baseline may be outside the current report window.
        # A proposed restart must always have an eligible source here.
        if point or action.get("restart"):
            _require(owns_observation_anchor(action, anchor, point), "anchor_source")
        if action.get("restart"):
            _require(point["comparison_eligible"] and point["value"] is not None, "restart")
    for scope in scopes:
        validate(scope["checks"], scope["guide"]["next"], [scope])
        if len(scopes) == 1 and not summary.get("other_attempts"):
            _require(scope["checks"] == parts, "local_choice")
        if scope["guide"].get("execution_change") and not any(
            a["active"] for a in scope.get("attempts", ())
        ):
            important = [
                r
                for r in scope["rows"]
                if r["context"] and (r["rest_changed"] or r["less_reserve"])
            ]
            _require(
                scope["checks"] == execution_checks(important, scope["target_id"], points),
                "execution_members",
            )
        if any(p["kind"] in {"rest_seconds", "rir", "safety"} for p in scope["checks"]):
            _require(scope["action_refs"] == references(scope["checks"]), "scope_refs")
        if scope.get("brief"):
            _require(scope["brief"]["action"] == scope["guide"]["next"], "local")
    claims = [c for c in summary.get("brief_claims", ()) if c["role"] == "action"]
    selected = [p for p in parts if p["tracks"]]
    _require(len(claims) == len(selected), "claims")
    indices = []
    evidence = summary["evidence"]
    for part, claim in zip(selected, claims, strict=True):
        _require(
            claim["text"] == part["text"] and len(claim["evidence"]) == len(part["tracks"]), "claim"
        )
        for i, tr in zip(claim["evidence"], part["tracks"], strict=True):
            _require(type(i) is int and 0 <= i < len(evidence), "index")
            entry = evidence[i]
            _require(
                entry["role"] == "action"
                and entry["target_id"] == tr["target_id"]
                and entry["series_id"]
                == (points[tr["refs"][0]].get("series_id") or tr["series_id"])
                and entry["text"] == part["text"]
                and entry["refs"] == tr["refs"],
                "binding",
            )
            indices.append(i)
        _require(
            claim["series_ids"] == [evidence[i]["series_id"] for i in claim["evidence"]],
            "claim_series",
        )
    _require(
        indices == summary.get("brief_links", {}).get("action", [])
        and len(indices) == len(set(indices)),
        "links",
    )
    if summary.get("overview"):
        _require(summary["overview"]["action_refs"] == references(parts), "overview")
