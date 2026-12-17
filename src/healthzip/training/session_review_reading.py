"""Short, frozen local readings. Raw values never grant plan or candidate authority."""

from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

from healthzip.analytics.report_observations import load_label as _load_label
from healthzip.science.contracts import canonical_hash, finite, instant

from .ontology import muscle_target_registry
from .plan_comparison import (
    bind_comparisons,
    changed_efforts,
    effort_text,
    plan_comparison,
    range_label,
    range_limit,
    range_text,
)

VERSION = "pretraining-reading-12"
_UNITS = {"repetitions": "次", "s": "秒", "m": "米"}
_SIDE = {"left": "左侧", "right": "右侧"}


def _unit(key):
    return _UNITS.get(key, key or "")


def load_label(value, unit, basis):
    label = _load_label(value, unit, basis)
    if value is None or unit == "level":
        return label
    # Keep the shared load semantics. Give the numeric value space in a
    # compact mobile line, including per-hand and per-side readings.
    return "".join((" " if i and c.isdigit() and label[i - 1].isalpha() else "") + c
                   for i, c in enumerate(label))


def _recent(track):
    return track["qualified_segment"]["recent_direction"] if track["direction"] != "insufficient" else None


def _ordinary(track):
    return track["measurement_mode"] == "repetitions" and track["load_basis"] != "assistance_setting"


def _track_phrase(track):
    """Use the shared run boundaries, including a flat end or a reversal."""
    if track["direction"] == "insufficient":
        return "暂不可比"
    summary = track["qualified_segment"]
    last = summary["recent_direction"]
    if last == "level":
        return "持平" if summary["pattern"] == "recorded_equal" else "末两次持平"
    if not _ordinary(track):
        quantity = {"秒": "时长", "米": "距离"}.get(_unit(track["unit"]), "次数")
        return quantity + ("末次增加" if last == "rise" else "末次减少")
    if summary["records"] == 2:
        return "末次增加" if last == "rise" else "末次回落"
    if summary["pattern"] == "fluctuating":
        if last == "rise" and summary["last"] < summary["max"]:
            return "末次回升，未回到此前高点"
        turns = [run["direction"] for run in summary["runs"] if run["direction"] != "level"]
        if len(turns) == 2:
            return "先升后回落" if last == "fall" else "先降后回升"
        return "波动后末次回落" if last == "fall" else "波动后末次回升"
    if len(summary["recent"]) == 1:
        return "末次回落" if last == "fall" else "末次增加"
    return "提高" if last == "rise" else "回落"


def _trend_key(track):
    """Describe coverage separately from direction, without parsing copy."""
    segment = track["qualified_segment"]
    return (_recent(track), segment["pattern"], len(segment["recent"]), segment["records"] == 2,
            segment["last"] != segment["max"], _ordinary(track), track["unit"])


def _slots(tracks):
    slots = defaultdict(list)
    for track in tracks:
        slots[track["position"], track["points"][-1].get("side")].append(track)
    return slots


def _exercise_phrase(tracks):
    eligible = [t for t in tracks if _recent(t)]
    if not eligible:
        if tracks and all(len(t["points"]) == 1 and t["points"][0]["comparison_eligible"] for t in tracks):
            return "已有实绩，尚不能判断趋势"
        return "暂不可比"
    directions = {_recent(t) for t in eligible}
    if len(directions) > 1:
        if len({t["position"] for t in eligible}) > 1:
            return "组位分化" if {"rise", "fall"} <= directions else "各组变化不一"
        return "不同条件表现分化" if {"rise", "fall"} <= directions else "不同条件下变化不一"
    if len({_trend_key(t) for t in eligible}) == 1:
        phrase = _track_phrase(eligible[0])
    else:
        phrase = {"rise": "末次增加", "fall": "末次回落", "level": "末两次持平"}[_recent(eligible[0])]
    if len(eligible) < len(tracks):
        return "部分条件下" + phrase
    return phrase


def _primary(tracks):
    """Prefer the declining position, then the earliest work position in the plan."""
    candidates = [t for t in tracks if t["direction"] != "insufficient"]
    if not candidates:
        candidates = [t for t in tracks if "review_physical_condition_incompatible" not in t["comparison_limitations"]] or tracks
    falling = [t for t in candidates if t["qualified_segment"]["recent_direction"] == "fall"]
    return min(falling or candidates, key=lambda t: (t["position"], -instant(t["points"][-1]["occurred_at"]).timestamp()),
               default=None)


def _sequence(track):
    if not track:
        return "尚无工作组记录"
    points = track["points"]
    if points[-1].get("target_change"):
        return "末次归属已更正，不再用于这个部位的比较"
    if any(p.get("ambiguous") for p in points[-3:]):
        return "同时记录或同场实例无法区分，先核对原组"
    strict = track["direction"] != "insufficient"
    recent = (points[track["qualified_start"]:] if strict else points)[-3:]
    same_day = len({p["date"] for p in recent}) < len(recent)
    values = []
    for point in recent:
        value = f"{point['value']:g}" if point["value"] is not None else "未记录"
        when = point["date"][5:] + " " + point["local_time"] + " " if same_day else ""
        values.append(when + value)
    separator = "→" if strict else "、"
    text = _SIDE.get(points[-1].get("side"), "") + separator.join(values) + " " + _unit(track["unit"])
    if same_day:
        text += "（含同日不同场）"
    if not strict:
        reasons = track["comparison_limitations"]
        if "outcome_series_observation_restricted" in reasons:
            return text + "，有不适或质量限制，不作严格对照"
        if "review_physical_condition_incompatible" in reasons:
            return text + "，器械或负荷条件待核对"
        if "review_training_protocol_incompatible" in reasons:
            protocol = track.get("training_protocol") or {}
            if not protocol:
                return text + "，上次未记录执行约定，本场先核对节奏、努力和休息"
            if protocol.get("rest_protocol") in (None, "", "unknown"):
                return text + "，上次未记录休息约定，本场先核对"
            return text + "，节奏、努力或休息条件待核对"
        if "review_interrupted_sequence" in reasons:
            return text + "，顺序或前序条件待确认，分开核对"
        if len(points) == 1 and points[0]["comparison_eligible"]:
            return text + "，仅有一次实绩"
        return text + "，同一组位的同条件训练日不足"
    if track["qualified_start"]:
        return text + "，仅比较最近一段同条件实绩"
    return text


def _track_load(track):
    last = track["points"][-1]
    return load_label(last["recorded_load"], last["recorded_unit"], track["load_basis"])


def _variants(variants):
    ordered = sorted(((p, t) for t in variants for p in t["points"]), key=lambda pair: instant(pair[0]["occurred_at"]))
    if any(p.get("ambiguous") for p, _ in ordered[-3:]):
        return "同时记录或同场实例无法区分，先核对原组"
    details = []
    latest = ordered[-1][1]
    paired = (_recent(latest) and ordered[-2][1] is latest
              and len(latest["points"]) - latest["qualified_start"] >= 2)
    for p, track in ordered[-3:-2] if paired else ordered[-3:]:
        if paired and track is latest and len(latest["points"]) - latest["qualified_start"] >= 3:
            continue
        load = load_label(p["recorded_load"], p["recorded_unit"], track["load_basis"])
        value = f"{p['value']:g} {_unit(track['unit'])}" if p["value"] is not None else "未记录"
        details.append(f"{load} {value}")
    if paired:
        details.append(f"{_track_load(latest)} {_sequence(latest)}")
        return "、".join(details) + "，只对照相邻同条件原组"
    return _SIDE.get(ordered[-1][0].get("side"), "") + "、".join(details) + "，只对照相邻同条件原组"


def _exercise_reading(tracks):
    if not tracks:
        return "暂不可比", "尚无工作组记录"
    slots = _slots(tracks)
    eligible = [t for t in tracks if _recent(t)]
    loads = {_track_load(t) for t in tracks}
    changed = any(len(variants) > 1 for variants in slots.values())
    details = []
    for (position, _), variants in sorted(slots.items(), key=lambda item: item[0][0]):
        label = f"第 {position} 组"
        if len(variants) > 1:
            detail = _variants(variants)
        else:
            track, = variants
            if len(loads) > 1 or changed:
                label += " " + _track_load(track)
            detail = _sequence(track)
        details.append(f"{label} {detail}")
    if changed:
        phrase = "条件有变，按原组分别看"
    else:
        phrase = _exercise_phrase(tracks)
    prefix = _track_load(tracks[0]) + "，" if len(loads) == 1 and not changed else ""
    if len(details) > 3:
        # The complete ledger remains accessible. Keep the priority group
        # even if it is not one of the first three work positions.
        focus = _primary(eligible or tracks)
        index = list(sorted(slots, key=lambda key: key[0])).index((focus["position"], focus["points"][-1].get("side")))
        details = [details[i] for i in (0, 1, max(2, index))] + ["其余组见最近实绩"]
    return phrase, prefix + "，".join(details)


def _missing_physical(action):
    history = action.get("history") or {}
    return bool(action["condition"].get("missing_comparability_fields") or
                (history.get("status") == "history_not_comparable" and any(
                    reason.startswith("daily_missing_") for reason in history.get("reason_codes", ()))))


def _recent_reading(action, repeated):
    tracks = action["comparison_trajectories"]
    side = action["condition"].get("side")
    if side in _SIDE:
        tracks = [t for t in tracks if t["points"][-1].get("side") == side]
    if repeated:
        direct = [t for t in tracks if "review_physical_condition_incompatible" not in t["comparison_limitations"]]
        matching = [t for t in direct if t["training_protocol"] == (action["condition"].get("reference_protocol") or {})]
        tracks = matching or direct
    primary = _primary(tracks)
    phrase, detail = _exercise_reading(tracks)
    # Distinguish previously recorded quantities from the stricter check
    # against the current plan. Missing rest terms do not erase past work.
    if (not action["goals"]["muscle_target_ids"] and tracks
            and all(not _recent(t) and "review_training_protocol_incompatible" in t["comparison_limitations"]
                    and not {"review_physical_condition_incompatible", "outcome_series_observation_restricted"}
                    .intersection(t["comparison_limitations"]) for t in tracks)):
        phrase = "本场条件待核对"

    # When the plan repeats an exercise with different equipment or tempo,
    # each instance gets its own compatible records. Other conditions remain
    # available under the full signed comparison tracks.
    matched = [t for t in tracks if not {"review_training_protocol_incompatible",
               "review_physical_condition_incompatible"}.intersection(t["comparison_limitations"])]
    records = sorted(({**p, "load_basis": t["load_basis"], "series_id": t["series_id"],
                       "equipment_instance_id": t["equipment_instance_id"]}
                      for t in matched or tracks for p in t["points"]), key=lambda p: instant(p["occurred_at"]))
    if tracks and _missing_physical(action):
        phrase = "历史实记，条件待核对"
        points = sorted(((p, t) for t in tracks for p in t["points"]),
                        key=lambda pair: instant(pair[0]["occurred_at"]))
        facts = []
        for point, track in points[-3:]:
            load = load_label(point["recorded_load"], point["recorded_unit"], track["load_basis"])
            value = f"{point['value']:g} {_unit(track['unit'])}" if point["value"] is not None else "未填"
            facts.append(f"{point['date']} 第 {track['position']} 组 {load} × {value}")
        detail = "、".join(facts) + "，暂不比较"
        primary = None
    return {"headline": f"{action['exercise_name']}｜{phrase}", "brief": detail,
            "instance_id": action["instance_id"], "target_ids": action["goals"]["muscle_target_ids"],
            "focus_position": primary["position"] if primary else None, "records": records,
            "recent_direction": _recent(primary) if primary else None}


def _same_scale(rows):
    """Only equal work positions on one side and scale share a quantity."""
    if not rows or any(len(row["tracks"]) != 1 for row in rows):
        return False
    tracks = [row["tracks"][0] for row in rows]
    return (all(_ordinary(t) and _recent(t) for t in tracks)
            and len({(t["position"], t["unit"], t["points"][-1]["side"]) for t in tracks}) == 1
            and not any(set(row["planned_sides"]) & _SIDE.keys() for row in rows))


def _common_change(rows):
    """The latest comparison can agree even when older runs diverge."""
    tracks = [row["tracks"][0] for row in rows]
    count = len(rows)
    last = _recent(tracks[0])
    if len({_trend_key(t) for t in tracks}) == 1:
        if last == "level" and tracks[0]["qualified_segment"]["pattern"] != "recorded_equal":
            return f"{count} 项动作的末两次持平"
        return f"{count} 项动作都{_track_phrase(tracks[0])}"
    if last == "level":
        return f"{count} 项动作末两次都持平"
    verb, trend = ("多", "提高") if last == "rise" else ("少", "回落")
    deltas = {t["qualified_segment"]["recent"][-1]["delta"] for t in tracks}
    title = f"{count} 项最近都" + (f"{verb}做 {abs(next(iter(deltas))):g} 次" if len(deltas) == 1 else trend)
    sustained = sum(len(t["qualified_segment"]["recent"]) > 1 for t in tracks)
    if sustained:
        title += f"，{sustained} 项连续{trend}"
    return title


def _activity(rows):
    """Date each movement by actual work, never by a neighbouring movement's latest visit."""
    latest = []
    for row in rows:
        points = [p for t in row["tracks"] for p in t["points"] if p.get("value") is not None
                  and not p.get("target_change")]
        if not points:
            continue
        end = max(instant(p["occurred_at"]) for p in points)
        matches = [p for p in points if instant(p["occurred_at"]) == end]
        if any(p.get("ambiguous") for p in matches) or len({p["session_id"] for p in matches}) != 1:
            continue
        latest.append((end, row["exercise_name"], matches[0]))
    if len({p["session_id"] for _, _, p in latest}) < 2:
        return ""
    by_day = defaultdict(set)
    for _, _, p in latest:
        by_day[p["date"]].add(p["session_id"])
    year = len({day[:4] for day in by_day}) > 1
    groups = defaultdict(list)
    for _, name, p in sorted(latest, key=lambda r: r[0], reverse=True):
        day = p["date"] if year else p["date"][5:]
        date = day.replace("-", "/")
        if len(by_day[p["date"]]) > 1:
            date += " " + p["local_time"]
        groups[date].append(name)
    current, *earlier = groups
    if not earlier:
        return ""
    sentences = [current + " 有" + "、".join(groups[current]) + "记录"]
    for day in earlier:
        note = "，此后暂无新增" if day.split()[0] != current.split()[0] else ""
        sentences.append("、".join(groups[day]) + "最近为 " + day + note)
    return "。".join(sentences) + "。"


def _target_reading(target, label):
    rows = target["exercises"]
    total, count = len(rows), target["comparable_exercise_count"]
    directions = {exercise["direction"] for exercise in rows} - {"insufficient"}
    direction = next(iter(directions)) if len(directions) == 1 else "mixed" if directions else "insufficient"
    comparable = [row for row in rows if row["direction"] != "insufficient"]
    latest = [{_recent(t) for t in row["tracks"] if _recent(t)} for row in comparable]
    recent = {next(iter(values)) for values in latest if len(values) == 1}
    same = count == total and count > 1 and _same_scale(rows)
    aligned = same and len(recent) == 1
    titles, details = [], []
    for row in rows:
        tracks = row["tracks"]
        phrase, detail = _exercise_reading(tracks)
        planned = set(row["planned_sides"]) & _SIDE.keys()
        measured = {t["points"][-1].get("side") for t in tracks} & planned
        if len(planned) > 1 and len(measured) == 1:
            phrase = _SIDE[next(iter(measured))] + phrase + "，" + _SIDE[next(iter(planned - measured))] + "未测"
        if aligned:
            segment = tracks[0]["qualified_segment"]
            if segment["records"] == 2 and any(r["tracks"][0]["qualified_segment"]["records"] > 2 for r in rows):
                detail += "（只有 2 次可比记录）"
            if _recent(tracks[0]) == "rise" and segment["last"] < segment["max"]:
                detail += "，末次回升，未回到此前高点"
        details.append(row["exercise_name"] + " " + detail)
        if row["direction"] != "insufficient":
            titles.append(row["exercise_name"] + phrase)
    if aligned:
        title = _common_change(rows)
        tracks = [r["tracks"][0] for r in rows]
        if (all(t["qualified_start"] == 0 and all(p["comparison_eligible"] for p in t["points"]) for t in tracks)
                and len({_trend_key(t) for t in tracks}) == 1
                and len({tuple(p["value"] for p in t["points"][-3:]) for t in tracks}) == 1
                and all(len({p["date"] for p in t["points"][-3:]}) == 3 for t in tracks)):
            details = [f"{count} 个动作的第 {tracks[0]['position']} 组，各自最近 3 次均为 {_sequence(tracks[0])}"]
    elif not count:
        title = "先看最近实绩，条件待核对" if target["historical_exercise_count"] else "尚无相同组位可核对的实绩"
    else:
        prefix = f"按各动作同条件组位，{total} 项中 {count} 项可比，" if count < total else ""
        if {"rise", "fall"} <= recent and _same_scale(comparable):
            prefix += "动作分化，"
        title = prefix + "，".join(titles)
    return {"headline": f"{label}｜{title}", "brief": "。".join(details), "direction": direction,
            "activity": _activity(rows)}


def attach_local_readings(actions, performance):
    labels = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    instances = Counter(action["exercise_id"] for action in actions)
    for action in actions:
        action["recent_reading"] = _recent_reading(action, instances[action["exercise_id"]] > 1)
    for target in performance["targets"]:
        target.update(_target_reading(target, labels.get(target["target_id"], "当前目标")))


def _distinct_observations(entries):
    seen = set()
    for entry in entries:
        for observation in entry.get("observation_actions", ()):
            prior = observation.get("prior_observation") or {}
            original = prior.get("baseline") or observation["baseline"]
            identity = (original["id"], original["revision"], observation["condition_key"])
            if identity not in seen:
                seen.add(identity)
                yield observation


def _waiting_values(observation, tracks):
    """Only a currently qualified, revision-matched adjacent pair is a change."""
    old = observation["baseline"]
    if old.get("value") is None:
        return "上次值待核对"
    value = f"{old['value']:g} {_unit(old.get('unit'))}"
    track = tracks.get((old["id"], old["revision"]))
    if track and _recent(track):
        # Waiting is a publication status. Read the same connected series
        # that would have been visible before a report was issued.
        value = _sequence(track)
    return value


def _limited_pair(observation):
    """A signed receipt may be readable without establishing a new comparable segment."""
    prior = observation.get("prior_observation") or {}
    pair = prior if prior.get("separate_actual") else observation.get("followup") or {}
    if (not pair.get("from_ref") or len(pair.get("recent", ())) > 1
            or not pair.get("history") or observation.get("historical_additions")
            or observation.get("interrupted") or pair.get("intervening_actuals")):
        return None
    return pair


def _unverified_work(observation):
    pair = _limited_pair(observation)
    return pair if pair and pair.get("missing_start") else None


def _stamps(points):
    year = len({p["date"][:4] for p in points}) > 1
    days = Counter(p["date"] for p in points)
    for p in points:
        date = p["date"] if year else p["date"][5:]
        time = " " + p["local_time"] if p.get("local_time") and days[p["date"]] > 1 else ""
        yield date.replace("-", "/") + time


def _dated_values(points):
    unit = _unit(points[0]["unit"])
    return "、".join(f"{stamp} {p['value']:g} {unit}" for p, stamp in zip(points, _stamps(points), strict=True))


def _followup(observation, tracks, *, distinguish=False, shared_start=False):
    from healthzip.workflows.observation_followup import execution_change, receipt_note

    status = observation["status"]
    position = observation["set_position"]
    group = f"第 {position} 个工作组" if distinguish else f"第 {position} 组"
    context = {
        "not_scheduled": "，本场未安排，不加练",
        "group_not_scheduled": "，本场未安排，不为复测加组",
        "ambiguous_instances": "，本场有多个同名动作，先核对是哪一个",
    }.get(observation.get("plan_status"), "")
    if observation.get("baseline_revision_change"):
        group += "（原组已订正）"
    if correction := receipt_note(observation):
        group += "（" + correction + "）"
    if status in {"baseline_ineligible", "new_record_ineligible", "baseline_not_in_current_evidence"}:
        return group + "原组或新记录受限，暂不比较" + context
    prior = observation.get("prior_observation") or {}
    if pair := _unverified_work(observation):
        from healthzip.workflows.observation_execution import start_note

        points = [pair["from_ref"], *pair["history"]]
        suffix = "" if shared_start else f"，{start_note(points, pretraining=True)}，原判断未更新"
        return f"{group} {_dated_values(points)}" + suffix + context
    if separate := prior.get("separate_actual"):
        anchor = prior["baseline"]
        change = execution_change({"followup_condition_changes": prior["execution_differences"],
                                   "followup": {"from_ref": anchor, "points": [separate]}})
        unit = _unit(anchor.get("unit"))
        return (f"{group}原参照 {anchor['date'][5:]} 的 {anchor['value']:g} {unit}，"
                f"{separate['date'][5:]} 已记录 {separate['value']:g} {unit}，"
                f"{''.join(change)}，原判断未更新" + context)
    if observation.get("historical_additions"):
        # Retain the issued or requalified anchor, never pair it with
        # an addition made visible after the report.
        return f"{group} {_waiting_values(observation, {})}" + context
    if observation.get("interrupted"):
        return group + "中途更换过条件，回到原条件后另行观察" + context
    if update := observation.get("followup"):
        values = [update["before"], *(p["value"] for p in (update.get("history") or update["points"]))]
        unit = _unit(update["from_ref"].get("unit"))
        text = group + " " + "→".join(f"{v:g}" for v in values) + " " + unit
        if status == "observed_under_changed_conditions":
            text += "，" + "".join(execution_change(observation))
        elif status == "descriptive_difference":
            text += "，仅对照实绩"
        elif status == "observed_rise" and (update.get("preceding_record") or {}).get("value", values[0]) > values[0]:
            text += "，末次回升" if values[-1] > values[-2] else ""
        elif update.get("prior_higher_record"):
            text += "，较此前高点仍偏低"
        return text + context
    wait = "，新条件另记" if status == "incompatible_conditions" else ""
    return f"{group} {_waiting_values(observation, tracks)}" + wait + context


def _history(issues, facts):
    tracks = {(p["id"], p["revision"]): t
              for action in facts["actions"] for t in action["comparison_trajectories"] for p in t["points"][-1:]}
    grouped = defaultdict(list)
    for item in issues:
        condition = item.get("comparison_condition") or {}
        grouped[(item["exercise_id"], condition.get("side"), canonical_hash(condition),
                 item["recorded_load"], item["recorded_load_unit"], condition.get("load_basis"))].append(item)
    # Only collapse identical runs for distinct exercises in the same sessions.
    # Keep revisions, separately updated slots and restrictions visible.
    runs = []
    if len({o["exercise_id"] for o in issues}) == len(issues) > 1:
        for o in issues:
            old = o["baseline"]
            track = tracks.get((old["id"], old["revision"]))
            if (o["status"] != "awaiting_observation" or o["plan_status"] != "selected"
                    or o.get("baseline_revision_change") or o.get("historical_additions") or o.get("interrupted")
                    or not track or not _recent(track) or not _ordinary(track) or track["points"][-1].get("side") in _SIDE):
                break
            runs.append(track)
    if len(runs) == len(issues) > 1:
        def signature(t):
            return (t["position"], t["unit"], t["qualified_start"],
                    tuple((p["session_id"], p["date"], p["value"]) for p in t["points"][t["qualified_start"]:][-3:]))
        if (len({signature(t) for t in runs}) == 1
                and len({_sequence(t) for t in runs}) == 1):
            names = "、".join(o["exercise"] + " " + _track_load(t) for o, t in zip(issues, runs, strict=True))
            return f"{names}，第 {runs[0]['position']} 组各为 {_sequence(runs[0])}，待观察。"
    paragraphs = []
    for (_, side, _, value, unit, basis), items in grouped.items():
        name = _SIDE.get(side, "") + items[0]["exercise"]
        distinguish = any(o.get("plan_status") != "selected" for o in items)
        paths = [[p["from_ref"], *p["history"]] for item in items if (p := _unverified_work(item))]
        same = len(paths) == len(items) > 1 and len({
            tuple((p["session_id"], p.get("prior_completed_work_sets") is None) for p in path)
            for path in paths}) == 1
        lines = [_followup(o, tracks, distinguish=distinguish, shared_start=same) for o in items]
        if same:
            from healthzip.workflows.observation_execution import start_note

            lines.append(start_note(paths[0], pretraining=True) + "，原判断未更新")
        waiting = [o for o in items if o["status"] == "awaiting_observation" and o["plan_status"] == "selected"
                   and not o.get("historical_additions") and not (o.get("prior_observation") or {}).get("separate_actual")]
        pending = ""
        if waiting:
            pending = "，待观察" if len(waiting) == len(items) else "，未更新的组待观察"
        additions = [o["set_position"] for o in items if o.get("historical_additions")]
        if additions:
            affected = _groups(additions) if len(additions) != len(items) else ""
            pending += f"。{affected}签发前的补录仅作历史，不计作跟进"
        paragraphs.append(f"{name} {load_label(value, unit, basis)}，" + "，".join(lines) + pending + "。")
    return "".join(paragraphs)


def _rest(protocol):
    value = (protocol or {}).get("rest_protocol")
    if value in (None, "", "unknown"):
        return ""
    label = str(value)
    return label[:-1] + " 秒" if label.endswith("s") and label[:-1].isdigit() else label


def _condition_change(action, target, track, assigned):
    """Check this slot even when another slot already has a signed question."""
    changes = set((assigned or {}).get("plan_condition_changes") or ())
    descriptions = []
    incomplete = _missing_physical(action)
    if track:
        point = track["points"][-1]
        if point.get("ambiguous") or point.get("target_change"):
            return "原组归属待确认，先核对记录。"
        old_load, planned = finite(point["recorded_load"]), finite(target.get("load_value"))
        old_unit, unit = point.get("recorded_unit"), target.get("load_unit")
        if ((unit and old_unit and unit != old_unit) or
                (target.get("load_basis") not in (None, "unknown") and track["load_basis"] not in (None, "unknown")
                 and target["load_basis"] != track["load_basis"])):
            descriptions.append("负荷单位或口径不同，分开记录")
        elif "review_physical_condition_incompatible" in point["comparison_limitations"]:
            old_machine, machine = track.get("equipment_instance_id"), action["condition"].get("equipment_instance_id")
            if not incomplete or (machine and old_machine and machine != old_machine):
                descriptions.append("器械或动作条件不同，按新条件另记")
        elif old_load is not None and planned is not None and old_load != planned and unit and unit == old_unit:
            changes.add("load_value")
        if point.get("exercise_position") is not None and point["exercise_position"] != action["position"]:
            changes.add("exercise_position")
        before = track.get("training_protocol") or {}
        now = action["condition"].get("reference_protocol") or {}
        old, new = _rest(before), _rest(now)
        if old != new:
            if old and new:
                descriptions.append(f"的休息约定从 {old} 改为 {new}，按新约定另记")
            else:
                descriptions.append(f"上次{'约定休息 ' + old if old else '未约定组间休息'}，"
                                    f"今天{'约定休息 ' + new if new else '未约定组间休息'}，先核对执行条件")
        if any(before.get(k) != now.get(k) for k in (set(before) | set(now)) - {"rest_protocol"}):
            descriptions.append("执行约定不同，按新条件另记")
    if "load_value" in changes and target.get("load_value") is not None:
        label = load_label(target["load_value"], target.get("load_unit"), target.get("load_basis"))
        descriptions.append(f"改为{label}，按新负荷另记")
    if "exercise_position" in changes:
        descriptions.append("动作顺序有变，按新位置另记")
    if incomplete and (track or assigned):
        descriptions.append("器械或动作条件待核对，暂不比较")
    if not descriptions and assigned:
        descriptions.append("器械或执行条件有变，按新条件另记")
    return "。".join(descriptions) + "。" if descriptions else ""


def _selected_tracks(action, observations):
    """Build the complete plan ledger before ranking a single observation."""
    rows = {row["set_uuid"]: row for row in action["original_plan"] if row.get("target")
            and row["completion_state"] in ("draft", "in_progress")}
    plans = {i: rows[uid] for i, uid in enumerate(action["plan_work_set_ids"], 1) if uid in rows}
    assigned = [o for o in observations if (o.get("plan") or {}).get("instance_id") == action["instance_id"]]
    matched = {p["series_id"] for p in action["recent_reading"]["records"]}
    recent = {}
    for track in action["comparison_trajectories"]:
        if track["position"] not in plans or track["series_id"] not in matched:
            continue
        prior = recent.get(track["position"])
        if not prior or instant(track["points"][-1]["occurred_at"]) > instant(prior["points"][-1]["occurred_at"]):
            recent[track["position"]] = track
    # A separate old variant must not override the latest compatible task.
    current = {track["points"][-1]["id"] for track in recent.values()}
    assigned = [o for o in assigned if o["plan_status"] != "conditions_changed"
                or o["baseline"]["id"] in current or o["set_position"] not in recent]
    changed = {o["set_position"]: o for o in assigned if o["plan_status"] == "conditions_changed"}
    ambiguous = any(o.get("plan_status") == "ambiguous_instances" and o["exercise_id"] == action["exercise_id"]
                    for o in observations)
    changes = {}
    for pos, row in plans.items():
        if text := _condition_change(action, row["target"], recent.get(pos), changed.get(pos)):
            changes[pos] = text
    return {"allowed": set(plans), "plans": plans, "recent": recent, "tracks": list(recent.values()),
            "observations": assigned, "ambiguous": ambiguous, "changes": changes}


def _plan_text(target):
    load = load_label(target.get("load_value"), target.get("load_unit"), target.get("load_basis"))
    lo, hi = finite(target.get("reps_min")), finite(target.get("reps_max"))
    if lo is not None and hi is not None:
        load += f" × {lo:g} 次" if lo == hi else f" × {lo:g}–{hi:g} 次"
    elif lo is not None:
        load += f"，下限 {lo:g} 次"
    elif hi is not None:
        load += f"，上限 {hi:g} 次"
    elif target.get("duration_s") is not None:
        load += f" × {target['duration_s']} 秒"
    elif target.get("distance_m") is not None:
        load += f" × {target['distance_m']} 米"
    if (reserve := finite(target.get("rir"))) is not None:
        load += f"，计划余力 {reserve:g} 次"
    return load


def _previous(track):
    point = track["points"][-1]
    count = point.get("prior_completed_work_sets")
    if count == 0 or (point.get("exercise_position") == 0 and track["position"] == 1):
        return ""
    if not point.get("set_started_at"):
        return "上次未填这组开始时刻，组前完成量待核对。"
    if count is None:
        return "上次做到这里前完成了哪些组还不清楚。"
    return f"上次做到这里前，已完成 {count} 个工作组。"


def _preceding_sets(selection, track):
    """Summarize this exercise only if all earlier work ended before the known start."""
    pos = track["position"]
    last = track["points"][-1]
    count = last.get("prior_completed_work_sets")
    if (pos < 2 or count is None or count < pos - 1 or not last.get("set_started_at")
            or not last.get("session_exercise_id")):
        return []
    refs = []
    for i in range(1, pos):
        item = selection["comparisons"].get(i)
        if not item:
            return []
        point = selection["recent"][i]["points"][-1]
        if (point["session_exercise_id"] != last["session_exercise_id"]
                or point["session_id"] != last["session_id"]
                or point["recorded_load"] != last["recorded_load"]
                or point["recorded_unit"] != last["recorded_unit"]
                or item["load_basis"] != track["load_basis"]
                or instant(point["occurred_at"]) > instant(last["set_started_at"])):
            return []
        refs.append({k: point[k] for k in ("id", "revision", "value", "position")})
    return refs


def _previous_work(selection, track):
    refs = _preceding_sets(selection, track)
    if not refs:
        return _previous(track), []
    rest = track["points"][-1].get("rest_recorded_s")
    recorded = f"实际休息 {rest:g} 秒" if rest is not None else "实际休息未填"
    total = sum(p["value"] for p in refs)
    amount = f"前 {len(refs)} 组合计 {total:g} 次" if len(refs) > 1 else f"第 1 组 {total:g} 次"
    return f"上次{amount}，{recorded}。", refs


def _panel(item, target, track, comparison):
    """Freeze only the display operands. No chart can qualify an observation."""
    previous = None
    if track:
        point = track["points"][-1]
        if not point.get("target_change") and not point.get("ambiguous") and point.get("value") is not None:
            exact = not point.get("rir_interval") and point.get("rir_qualifier") in (None, "exact")
            previous = {"id": point["id"], "revision": point["revision"], "date": point["date"],
                        "occurred_at": point["occurred_at"], "value": point["value"], "unit": _unit(track["unit"]),
                        "load": _track_load(track), "rir": point.get("rir") if exact else None,
                        "rir_qualifier": point.get("rir_qualifier"), "rir_interval": point.get("rir_interval")}
    relation, caption = None, ""
    if comparison and previous and not _state_limited(item):
        value = previous["value"]
        relation = comparison["relation"]
        if relation == "below":
            caption = f"今天下限比上次多 {comparison['lower'] - value:g} 次，先核对今天的安排。"
        elif relation == "above":
            caption = f"上次高于今天上限 {value - comparison['upper']:g} 次，先核对安排。"
        else:
            caption = {"exact": "上次与今天目标相同。", "inside": "上次在今天计划范围内。",
                       "floor": "上次刚到今天计划下限。", "ceiling": "上次达到今天计划上限。"}[relation]
    return {
        "target": {k: target.get(k) for k in ("reps_min", "reps_max", "duration_s", "distance_m", "rir",
                                               "load_value", "load_unit", "load_basis")},
        "load": load_label(target.get("load_value"), target.get("load_unit"), target.get("load_basis")),
        "relation": relation, "caption": caption, "previous": previous,
    }


def _group_rows(item, selection):
    rest = _rest(item["condition"].get("reference_protocol"))
    for pos, row in selection["plans"].items():
        track = selection["recent"].get(pos) if not selection["ambiguous"] else None
        effort = [e for e in selection["efforts"] if e["set_position"] == pos]
        comparison = plan_comparison(selection["comparisons"].get(pos))
        name = selection["label"] + f"第 {pos} 组"
        plan = _plan_text(row["target"])
        receipt = selection["receipts"].get(pos)
        size = max(3, len(receipt["records"])) if receipt else 3
        records = track["points"][-size:] if track else []
        last = ""
        if records:
            p = records[-1]
            if not p.get("ambiguous") and not p.get("target_change") and p.get("value") is not None:
                date = p["date"]
                last = f"{int(date[5:7])} 月 {int(date[-2:])} 日记录 {_track_load(track)} × {p['value']:g} {_unit(track['unit'])}。"
        yield {"label": name, "instance_id": item["instance_id"], "set_position": pos,
               "set_uuid": row["set_uuid"], "revision": row["revision"],
               "plan": "本场计划 " + plan + ("，约定休息 " + rest if rest else "，未约定组间休息") + "。",
               "current": f"{name}，今天计划 {plan}。{last}",
               "panel": _panel(item, row["target"], track, comparison),
               "comparison": range_text(comparison) if comparison else "",
               "change": selection["changes"].get(pos, ""),
               "course": _sequence(track) if track else "没有可确认归属的原组。",
               "equipment": track.get("equipment_instance_id") if track else None,
               "protocol": track.get("training_protocol") if track else None,
               "effort": effort_text(effort, reminder=False) if effort else "",
               "previous": _previous(track) if track else "", "points": records}


def _changes(selection):
    changes = selection["changes"]
    if not changes:
        return ""
    # Only describe unchanged loads when they were actually matched.
    kept = defaultdict(list)
    for position, item in selection["comparisons"].items():
        kept[load_label(item["load_value"], item["load_unit"], item["load_basis"])].append(position)
    parts = [_groups(positions) + "仍是" + label for label, positions in kept.items()]
    grouped = defaultdict(list)
    for pos, text in changes.items():
        grouped[text].append(pos)
    only = "只有" if len(changes) == 1 and kept and len(selection["comparisons"]) + 1 == len(selection["plans"]) else ""
    parts.extend(only + _groups(positions) + text.rstrip("。") for text, positions in grouped.items())
    if all(text.endswith("，按新负荷另记。") for text in changes.values()):
        parts = [text.removesuffix("，按新负荷另记") for text in parts]
        parts.append("换重的组另记")
    return selection["label"] + "，" + "，".join(parts) + "。"


def _groups(positions):
    ordered = sorted(set(positions))
    if len(ordered) > 2 and ordered[-1] - ordered[0] + 1 == len(ordered):
        return f"第 {ordered[0]} 至 {ordered[-1]} 组"
    return "第 " + "、".join(map(str, ordered)) + " 组"


def _observe(selection, position):
    """A purpose and a way to revisit it. No selection grants a plan change."""
    tracks = selection["tracks"]
    relevant = next((t for t in tracks if t["position"] == position), None)
    active = [o for o in selection["observations"] if o["set_position"] == position]
    if any((o.get("prior_observation") or {}).get("separate_actual") for o in active):
        return ("核对实际休息和执行条件，按实际完成情况记录。", "较晚的实绩已记录，执行条件还不能直接对照。",
                "等同条件下有新记录，再更新原判断。")
    if any(o.get("historical_additions") for o in active):
        return ("补录只作历史，核对训练时间和执行条件。", "补录训练开始于上次签发前。", "出现签发后的同条件实绩再核对。")
    if any(o["status"] in {"observed_under_changed_conditions", "descriptive_difference", "incompatible_conditions"}
           for o in active):
        return ("核对执行条件，记录实际休息和完成量。", "近期记录的执行条件有差异或待核对。", "条件一致时再对照相同组位。")
    if not relevant or not _recent(relevant):
        if relevant and "review_training_protocol_incompatible" in relevant["comparison_limitations"]:
            return ("核对节奏、努力和实际休息，留下可比起点。", "原始记录仍在，执行条件尚未确认一致。", "条件一致后再比较同一工作组。")
        if relevant and "review_interrupted_sequence" in relevant["comparison_limitations"]:
            if not relevant["points"][-1].get("set_started_at"):
                return ("选“开始本组”再记录次数和实际休息。", "上次缺组开始时刻，组前完成量待核实。",
                        "有同条件实绩后再核对变化。")
            return ("核对顺序与此前做完的组，再记录本次实绩。", "近期有不可比记录。", "同条件下再有实绩才看变化。")
        return ("记录实际负荷、完成量和休息，留下可比起点。", "相同条件下的可比记录还不够。", "下次同条件下核对同一组位。")
    group = _groups([position])
    direction = _recent(relevant)
    if not _ordinary(relevant):
        return (f"按计划核对{group}的实际记录，确认单位和执行条件。", "这项任务要按原测量方式比较。",
                "只在相同条件下核对同一组，不据此改变负荷。")
    if direction == "fall":
        falling = [t["position"] for t in tracks if _recent(t) == "fall" and _ordinary(t)
                   and (t is relevant or t["position"] in selection["comparisons"]
                        and not range_limit(selection["comparisons"][t["position"]]))]
        affected = _groups(falling)
        accumulated = relevant["qualified_segment"]["trailing_decreases"] > 1
        if accumulated or any(p > 1 for p in falling):
            earlier, _ = _previous_work(selection, relevant)
            sequence = f"（最近 {_sequence(relevant)}）" if accumulated and len(falling) == 1 else ""
            purpose = f"重点看{affected}{sequence}，记录实际休息。{earlier}"
            if any(_recent(t) == "rise" and t["position"] == 1 for t in tracks):
                purpose += "不为追首组高点改变节奏。"
            reason = f"{group}连续回落。" if accumulated else f"{affected}末次回落。"
            return purpose, reason, "哪组回升就只更新哪组。反复偏低再核对其他组和近期安排。"
        return (f"看{affected}的回落是否重复，记录实际休息和动作执行。", f"{group}只看到一次回落。",
                "回到原水平会削弱持续下降的判断，若仍回落再检查动作执行。")
    if direction == "rise":
        bounce = relevant["qualified_segment"]["pattern"] == "fluctuating"
        word = "回升" if bounce else "改善"
        return (f"按计划看{group}的{word}能否保持，不追历史次数。", f"{group}最近一次{word}。",
                "继续保持再按当前计划核对进阶条件。单次下降分开看。")
    # A level tail need not mean the entire recent history was level.
    points = relevant["points"][relevant["qualified_start"]:][-3:]
    if len(points) == 3 and points[0]["value"] != points[-1]["value"]:
        then = points[0]
        date = then["date"]
        label = f"{int(date[5:7])} 月 {int(date[-2:])} 日"
        if len({p["date"] for p in points}) < 3:
            label += " " + then["local_time"]
        prior = f"{label}的 {then['value']:g} 次"
        if then["value"] > points[-1]["value"]:
            return (f"最近两次均为 {points[-1]['value']:g} 次，低于 {prior}，看{group}能否回升，记录实际休息和动作执行。",
                    "同条件下只出现一次下降，随后持平。",
                    "回升会削弱持续偏低的判断，不必追回高点。")
        return (f"最近两次均为 {points[-1]['value']:g} 次，高于 {prior}，看{group}的改善能否保持，记录实际休息。",
                "同条件下增加后持平。", "继续保持再核对已有计划的进阶条件。")
    if any((o.get("followup") or {}).get("prior_higher_record") for o in active):
        return (f"核对{group}是否仍偏低，记录实际休息和执行。", "末两次相同，但仍低于此前可比记录。",
                "只在相同条件下复核。若反复偏低，再扩大核对范围。")
    if selection["efforts"]:
        return ("按实际完成情况记录。", "同条件下次数持平。", "下次核对同组的余力和实际休息。")
    return ("按当前计划常规记录即可。", "最近两次同条件实绩持平。",
            "若负荷、努力程度或任务改变，按新条件另比。")


def _today_action(action, selection, position):
    name = selection["label"]
    check = action.get("local_applicability") or {}
    status = check.get("status")
    limitations = list(dict.fromkeys([*check.get("limitations", ()), *check.get("pending", ())]))
    plan = _changes(selection)
    if limitations or status in {"restricted", "fatigue"} or check.get("candidate_permitted") is False:
        flagged = "、".join(limitations) or {"restricted": "相关不适", "fatigue": "明显疲劳"}.get(status, "局部状态待确认")
        if status == "history_pending":
            return (f"{name}，{flagged}。先核对本场感受和热身反应。{plan}",
                    "历史记录尚待复核，不能据此判断今天仍受限。",
                    "核对相同条件下的实际完成、停止原因和动作质量，再评估安排。")
        return (f"{name}，{flagged}。先处理当天状态，不为复测追次数。{plan}",
                "当天状态优先于历史表现。", "核对不适、疲劳和热身反应后再评估安排，如实记录调整。")
    if not selection["allowed"]:
        return (f"{name}尚未选定工作组计划，先核对状态与安排，记录实际负荷和完成量，不为复测加组。",
                "本场没有适用的工作组目标。", "选定安排后再核对相同组位。")
    first = "先核对疲劳、不适和热身反应。" if status != "conditional" else "热身正常且状态未变时，"
    if selection["ambiguous"]:
        return (f"{name}有多个同名动作，先核对本场安排和器械。", "不能用同一条旧实绩替多个动作作判断。",
                "确认对应的动作和组位，再分别记录。")
    if plan:
        return (f"{plan}先核对安排。{first}如实记录。",
                "本场条件和上次不同。", "只用当前条件下的实绩继续比较，另记实际调整。")
    if receipt := selection["receipts"].get(position):
        if receipt["kind"] == "recorded":
            return (f"{name}第 {position} 组，上次记录 {receipt['sequence']}。{receipt['prompt']}",
                    "只核对原组记录与本次计划下限，不据此判断表现变化。",
                    "按计划记录各组，开始时刻和实际休息齐全后再核对同条件变化。")
        return (f"上次关注{name}第 {position} 组，{receipt['sequence']}。{receipt['prompt']}",
                "次数分别来自两场实绩，不把计划休息当作实际休息。",
                "前序训练和执行条件能核对后，再比较这个组位。")
    track = selection["recent"].get(position)
    if track and "review_training_protocol_incompatible" in track["comparison_limitations"]:
        if not _rest(track.get("training_protocol")) and not _rest(action["condition"].get("reference_protocol")):
            return (f"{name}第 {position} 组，未约定组间休息，前后执行是否一致还不清楚。{first}记录实际休息和完成情况。",
                    "旧记录只作历史，不能据此判断本场差距。", "约定和实际执行都能核对时，再比较同一组。")
    if status != "conditional":
        return (f"{name}，{first}按实际情况记录。", "今天的状态待确认。", "确认当日状态后再核对执行和休息。")
    purpose, why, reassess = _observe(selection, position)
    evidence = selection["comparisons"].get(position)
    comparison = plan_comparison(evidence)
    limit = range_limit(evidence) if evidence else None
    if evidence and not comparison and limit:
        return f"{name}第 {position} 组，{first}{limit[0]}", why, limit[1]
    if comparison:
        info = range_text(comparison, plan=_plan_text(selection["plans"][position]["target"]))
        relation = comparison["relation"]
        relevant = next(t for t in selection["tracks"] if t["position"] == position)
        level = _recent(relevant) == "level" and all(
            p["value"] == comparison["records"][-1]["value"] for p in comparison["records"])
        if len(comparison["records"]) == 1:
            level = True
            why = "一次有效记录可核对今天的范围，只作起点，不能判断趋势。"
            reassess = "同条件下再有记录时核对变化。"
        if limit:
            purpose, reassess = limit
            records = comparison["records"]
            if (len(records) == 3 and _recent(relevant) == "level"
                    and records[0]["value"] != records[-1]["value"]):
                direction = "高于" if records[-1]["value"] > records[0]["value"] else "低于"
                purpose = (f"最近两次均为 {records[-1]['value']:g} 次，"
                           f"{direction}再前一次的 {records[0]['value']:g} 次。" + purpose)
        elif relation == "below":
            check_range = "先核对今天的安排，按实际完成情况记录。"
            purpose = check_range if level else check_range + purpose
        elif level:
            purpose = "" if selection["efforts"] else "按当前计划常规记录即可。"
        if not limit and _recent(relevant) == "fall" and relevant["qualified_segment"]["trailing_decreases"] > 1:
            purpose += "不追此前高点。"
        if not limit and _recent(relevant) == "fall":
            reassess = "同条件回升会削弱回落判断。" + reassess
        return f"{name}{info}{first}{purpose or '按实际完成情况记录。'}", why, reassess
    return f"{name}，{first}{purpose}", why, reassess


def _duration(minutes):
    hours, remainder = divmod(minutes, 60)
    return " ".join(part for part in (f"{hours:g} 小时" if hours else "",
                                       f"{remainder:g} 分" if remainder or not hours else "") if part)


def _today_body(facts, action):
    row = ((facts.get("body") or {}).get("review_baselines") or {}).get("main_sleep") or {}
    if not row.get("at") or not row.get("current_source_ids") or row.get("value") is None:
        return ""
    zone = ZoneInfo(facts["timezone"])
    at = instant(row["at"]).astimezone(zone)
    cutoff = instant(facts["cutoff_time"]).astimezone(zone)
    if at > cutoff:
        return ""
    when = "今天" if at.date() == cutoff.date() else f"{at.month} 月 {at.day} 日"
    text = f"{when}主睡眠 {_duration(row['value'])}（{at:%H:%M} 结束）。"
    if row["status"] == "incomplete_episode":
        if row.get("episode_complete") is False:
            return text + "记录不完整，先核对睡眠时段。"
        return text + "整夜时长未知，不与此前整晚记录比较。"
    if row["status"] == "unknown_protocol":
        return text + "来源、设备或协议不明，不作个人比较。"
    if row["status"] != "available":
        return text + "同来源和协议的可比记录不足。"
    median = row["baseline_median"]
    diff = row["value"] - median
    delta = f"{'多' if diff > 0 else '少'} {abs(diff):g} 分钟" if diff else "相同"
    text += f"对照此前同源 {row['baseline_daily_n']} 晚中位数 {_duration(median)}，{delta}。短期参照不代表常态。"
    if (action.get("local_applicability") or {}).get("status") == "conditional":
        return text + "你自评不疲劳，结合热身核对安排。单晚不能判断恢复。"
    return text + "单晚读数不能判断恢复。"


def _body_summary(body, sleep, action):
    """Only a trusted same-day reading may supply the compact comparison."""
    check = action.get("local_applicability") or {}
    state = ""
    if check.get("limitations") or check.get("pending") or check.get("candidate_permitted") is False:
        state = "、".join(dict.fromkeys([*check.get("limitations", ()), *check.get("pending", ())]))
    elif any(item.get("scope_status") == "unrelated" for item in check.get("observations", ())):
        state = "已确认所报不适与本动作无关，仍需核对疲劳与热身反应。"
    elif check.get("status") == "conditional":
        state = "自评无相关不适、不疲劳，热身如常再对照。"
    elif check.get("status") == "fatigue":
        state = "已记录明显疲劳，先处理当天状态。"
    else:
        pending = "自评待确认" if check.get("observations") else "今天还未自评"
        state = f"{pending}，先核对疲劳、不适和热身反应。"
    result = {"state": state, "reading": body or "今天暂无可确认的主睡眠记录。", "reference": "", "note": ""}
    if sleep:
        delta = sleep["value"] - sleep["baseline_median"]
        change = f"{'多' if delta > 0 else '少'} {abs(delta):g} 分" if delta else "相同"
        result["reading"] = f"主睡眠 {_duration(sleep['value'])}"
        result["reference"] = (f"同源 {sleep['baseline_daily_n']} 晚中位数 "
                               f"{_duration(sleep['baseline_median'])}，{change}。")
        result["note"] = ("先核对记录是否完整，结合感受和热身判断。" if delta < 0 else "单晚不能判断恢复。")
    return result


def _state_limited(action):
    check = action.get("local_applicability") or {}
    return (check.get("status") != "conditional" or check.get("limitations") or check.get("pending")
            or check.get("candidate_permitted") is False)


def _select_all(actions, observations):
    selections = {a["instance_id"]: _selected_tracks(a, observations) for a in actions}

    def key(item):
        return (item["exercise_id"], item["condition"].get("condition_key"),
                canonical_hash(item["condition"].get("reference_protocol")))

    identities = Counter(key(a) for a in actions)
    names = Counter(a["exercise_name"] for a in actions)
    for item in actions:
        selected = selections[item["instance_id"]]
        name = item["exercise_name"]
        label = _SIDE.get(item["condition"].get("side"), "") + name
        if names[name] > 1:
            label = f"第 {item['position'] + 1} 项" + label
        selected["label"] = label
        if identities[key(item)] > 1:
            selected["ambiguous"] = True
        if selected["ambiguous"]:
            selected["changes"] = {}
        selected["comparisons"] = bind_comparisons(item, selected)
        selected["efforts"] = [] if _state_limited(item) else [
            dict(e, label=label) for e in changed_efforts(selected["comparisons"])]
        selected["outside"] = sorted(pos for pos, evidence in selected["comparisons"].items()
                                     if (plan_comparison(evidence) or {}).get("relation") in {"below", "above"})
        selected["receipts"] = {} if _state_limited(item) or selected["ambiguous"] else {
            t["position"]: receipt for t in selected["tracks"]
            if (receipt := _pending_receipt(item, selected, t))
        }
        if not (selected["receipts"] or selected["changes"] or selected["ambiguous"] or _state_limited(item)):
            for t in selected["tracks"]:
                if note := _recorded_plan_note(item, selected, t):
                    selected["receipts"][t["position"]] = note
        selected["groups"] = list(_group_rows(item, selected))
        selected["falling"] = [t for t in selected["tracks"] if _recent(t) == "fall"
                               and t["position"] in selected["comparisons"]]
    return selections


def _recorded_sets(selection, track):
    """Work ordinals in one instance, independent of execution chronology."""
    last = track["points"][-1]
    refs = []
    for i in range(1, track["position"]):
        other = selection["recent"].get(i)
        if not other or not _ordinary(other) or other["load_basis"] != track["load_basis"]:
            return []
        point = other["points"][-1]
        if (not last.get("session_exercise_id") or point.get("ambiguous") or point.get("target_change")
                or point.get("value") is None or point["position"] != i
                or any(point.get(k) != last.get(k) for k in (
                    "session_id", "session_exercise_id", "recorded_load", "recorded_unit", "side"))):
            return []
        refs.append({k: point[k] for k in ("id", "revision", "value", "position", "session_exercise_id")})
    return refs


def _recorded_plan_note(item, selection, track):
    """Retain a signed focus without admitting it to comparisons or follow-up."""
    pos, point = track["position"], track["points"][-1]
    if (not _ordinary(track) or point.get("set_started_at") or _recent(track)
            or not point["comparison_eligible"] or point.get("ambiguous") or point.get("target_change")
            or point.get("position") != pos or point.get("value") is None):
        return None
    prior = [o["prior_observation"] for o in selection["observations"]
             if o["set_position"] == pos and o["status"] == "baseline_ineligible"
             and o["plan_status"] == "selected" and (o.get("prior_observation") or {}).get("was_focus")
             and not any(o.get(k) for k in ("baseline_revision_change", "interrupted", "historical_additions"))]
    if len(prior) != 1 or any(prior[0]["baseline"].get(k) != point.get(k) for k in ("id", "revision", "value")):
        return None
    plan = selection["plans"][pos]
    target, condition = plan["target"], item["condition"]
    lower, upper = finite(target.get("reps_min")), finite(target.get("reps_max"))
    if (target.get("set_type", "work") != "work" or lower is None or lower <= point["value"]
            or (upper is not None and upper < lower) or track["load_basis"] in (None, "", "unknown")
            or track["load_basis"] != target.get("load_basis") or track["load_basis"] != condition.get("load_basis")
            or not track["equipment_instance_id"] or track["equipment_instance_id"] != condition.get("equipment_instance_id")
            or track["training_protocol"] != condition.get("reference_protocol") or point.get("side") != condition.get("side")
            or not target.get("load_unit") or target["load_unit"] != point.get("recorded_unit")
            or finite(target.get("load_value")) is None or finite(target["load_value"]) != finite(point.get("recorded_load"))):
        return None
    refs = _recorded_sets(selection, track)
    prompt = f"本次计划 {_plan_text(target)}，上次距本次下限差 {lower - point['value']:g} 次。"
    if refs:
        prompt += f"上次{_groups(range(1, pos))}记录合计 {sum(r['value'] for r in refs):g} 次。"
    rest = point.get("rest_recorded_s")
    if rest is not None:
        method = "手记" if point.get("rest_recorded_method") == "manual" else "记录"
        prompt += f"本组上次实际休息{method} {rest:g} 秒。"
    prompt += "缺组开始时刻，组前完成量待核实。轮到本组时点“开始本组”，不为追次数改计划。"
    return {"instance_id": item["instance_id"], "exercise_position": item["position"],
            "set_position": pos, "set_uuid": plan["set_uuid"], "revision": plan["revision"],
            "load": _track_load(track), "label": selection["label"], "kind": "recorded",
            "records": [{k: point[k] for k in ("id", "revision", "date", "session_exercise_id", "value")}],
            "sequence": _dated_values([point]), "prompt": prompt, "previous": "",
            "recent_direction": None, "relation": None, "missing_start": True,
            "recorded_sets": refs, "preceding_sets": [],
            "source_question_ids": [prior[0]["source_id"]], "sources": prior[0].get("sources", [])}


def _pending_receipt(item, selection, track):
    """Bind both raw endpoints to a signed question, without granting a range or direction."""
    pos = track["position"]
    if pos in selection["changes"] or pos not in selection["plans"] or not _ordinary(track):
        return None
    candidates = [o for o in selection["observations"] if o["set_position"] == pos
                  and o["plan_status"] == "selected" and (o.get("prior_observation") or {}).get("was_focus")
                  and o["status"] in {"awaiting_observation", "observed_under_changed_conditions"}
                  and not o.get("baseline_revision_change") and _limited_pair(o)]
    if len(candidates) != 1:
        return None
    observation, = candidates
    pair = _limited_pair(observation)
    points = [pair["from_ref"], *pair["history"]]
    refs = [(p["id"], p["revision"]) for p in points]
    rows = track["points"][-len(refs):]
    if (refs != [(p["id"], p["revision"]) for p in rows]
            or any(p.get("ambiguous") or p.get("target_change") or not p["comparison_eligible"] for p in rows)):
        return None
    plan = selection["plans"][pos]
    prior = observation["prior_observation"]
    from healthzip.workflows.observation_execution import (
        execution_note,
        record_delta,
        rest_note,
        start_note,
    )
    from healthzip.workflows.observation_followup import receipt_note

    first, latest = points[-2:]
    delta = record_delta(first, latest)
    watch = "再核对这组"
    if delta:
        watch = ("看增加的次数能否保持" if latest["value"] > first["value"] else
                 "看同条件下是否仍少" if latest["value"] < first["value"] else "看相同次数能否重复")
    revision = receipt_note(observation)
    prompt = (revision + "。" if revision else "") + (f"{delta}。" if delta else "")
    changes = pair.get("execution_differences") or observation.get("followup_condition_changes")
    if pair.get("missing_start") and not set(changes or ()) - {
            "rest_seconds", "rest_recorded_method", "prior_completed_work_sets", "exercise_position"}:
        prompt += rest_note(points, pair.get("recent", ()), pretraining=True) + "。"
        prompt += start_note(points, pretraining=True) + "，原判断未更新。"
    elif changes:
        action = {"followup": pair, "followup_condition_changes": changes}
        prompt += execution_note(action, pretraining=True) + "。"
    else:
        return None
    comparison = selection["comparisons"].get(pos)
    limit = range_limit(comparison) if comparison else None
    if limit:
        prompt += limit[0]
    else:
        effort = "、自报余力" if set(changes or ()) & {"rir", "rir_interval", "rir_qualifier"} else ""
        prompt += f"今天按计划记录实际休息{effort}和次数，{watch}。"
    return {"instance_id": item["instance_id"], "exercise_position": item["position"],
            "set_position": pos, "set_uuid": plan["set_uuid"], "revision": plan["revision"],
            "planned_rir": finite(plan["target"].get("rir")), "load": _track_load(track),
            "records": [{key: p[key] for key in ("id", "revision", "date", "value")} for p in points],
            "sequence": _dated_values([first, latest]), "label": selection["label"], "prompt": prompt,
            "recent_direction": None, "relation": None, "kind": "execution", "missing_start": bool(pair.get("missing_start")),
            "record_delta": delta,
            "source_question_ids": [prior["source_id"]], "sources": prior.get("sources", []), "previous": ""}


def _watch_item(item, selection, track):
    """Carry each eligible question, not a guessed task from the display order."""
    pos = track["position"]
    if receipt := selection["receipts"].get(pos):
        return receipt
    evidence = selection["comparisons"].get(pos)
    if not evidence or len(evidence["records"]) < 2 or not _recent(track):
        return None
    points = evidence["records"]
    values = [point["value"] for point in points]
    direction = _recent(track)
    linked = [o for o in selection["observations"] if o["set_position"] == pos and o.get("prior_observation")]
    limited = next((o["prior_observation"] for o in linked if o["prior_observation"].get("separate_actual")), None)
    kind, prompt = "", ""
    if limited:
        latest = limited["separate_actual"]
        if (latest["id"], latest["revision"]) != (points[-1]["id"], points[-1]["revision"]):
            return None
        # The original comparison is still limited. A later signed segment
        # may stand on its own only with the same original IDs and revisions.
        recent = limited.get("recent") or []
        suffix = recent[-min(len(recent), len(points)):]
        aligned = len(suffix) >= 2 and [(p["id"], p["revision"]) for p in suffix] == [
            (p["id"], p["revision"]) for p in points[-len(suffix):]]
        if not aligned:
            kind = "execution"
            from healthzip.workflows.observation_execution import execution_note, next_check

            action = {"followup": limited, "followup_condition_changes": limited["execution_differences"]}
            boundary = range_limit(evidence)
            prompt = execution_note(action, pretraining=True) + "。"
            prompt += boundary[0] if boundary else next_check(action, pretraining=True) + "。"
        else:
            points = points[-len(suffix):]
            values = values[-len(suffix):]
    if not kind:
        if direction == "fall" or direction == "level" and values[-1] < values[0]:
            kind, prompt = "fall", "记录实际休息，看能否回升。"
        elif direction == "rise" and linked and (
            track["qualified_segment"]["pattern"] == "fluctuating"
            or any(o["status"] == "observed_rise" for o in linked)
        ):
            kind, prompt = "rebound", "看这次回升能否保持，记录实际休息。"
            points = points[-2:]
        elif limited:
            kind, prompt = "new_segment", "在新条件下继续对照，旧问题仍待核对。"
        else:
            return None
    if kind in {"fall", "rebound"}:
        limit = range_limit(evidence)
        if limit:
            kind, prompt = "plan", limit[0]
        elif evidence["relation"] == "below":
            gap = evidence["lower"] - values[-1]
            prompt = f"先核对今天的计划（{range_label(evidence)}），上次距本次下限差 {gap:g} 次。" + prompt
        if kind == "fall":
            prompt += "同条件回升会削弱回落判断。"
    waiting = (not limited and any(o["prior_observation"].get("was_focus") and o["status"] == "awaiting_observation"
                            for o in linked) and any(
            instant(t["points"][-1]["occurred_at"]) > instant(points[-1]["occurred_at"])
            for t in selection["tracks"] if t is not track and t["position"] < pos))
    if waiting:
        prompt = f"上次关注的这一组尚无新记录。最近是 {points[-1]['date'][5:].replace('-', '/')}。" + prompt
    elif linked and any(o["prior_observation"].get("was_focus") for o in linked):
        # Keep the qualified sequence as-is. These dates describe the very
        # same records and make the latest movement independently locatable.
        prompt = "记录日期 " + "、".join(_stamps(track["points"][-len(points):])) + "。" + prompt
    if limited and kind not in {"execution", "new_segment"}:
        prompt += "只看最近一段，原判断未更新。"
    if any(n < pos for n in selection["changes"]):
        prompt = "前面组的计划已变，看实际执行后再判断能否同条件比较。" + prompt
    sequence = ("、" if kind == "execution" else "→").join(f"{p['value']:g}" for p in points) + " 次"
    previous, preceding = _previous_work(selection, track)
    return {**evidence, "records": points, "kind": kind, "sequence": sequence, "waiting": waiting,
            "sources": [src for o in linked for src in o["prior_observation"].get("sources", ())],
            "recent_direction": direction, "preceding_sets": preceding,
            "load": _track_load(track), "label": selection["label"], "prompt": prompt,
            "previous": previous, "exercise_position": item["position"]}


def _origin_context(track, selected, task):
    """Only the same unchanged signed pair may explain why this slot was watched."""
    candidates = [o for o in selected["observations"] if o["set_position"] == track["position"]
                  and o["plan_status"] == "selected" and (o.get("prior_observation") or {}).get("origin")
                  and not any(o.get(k) for k in ("baseline_revision_change", "interrupted", "historical_additions"))]
    if len(candidates) != 1:
        return
    observation, = candidates
    prior = observation["prior_observation"]
    origin = prior["origin"]
    before, anchor = origin.get("preceding_record"), origin["baseline"]
    if not before or anchor.get("unit") != "repetitions":
        return

    def key(p):
        return p["id"], p["revision"], p["value"]

    rows = track["points"]
    if not any(key(left) == key(before) and key(right) == key(anchor)
               and all(p["comparison_eligible"] and not p.get("ambiguous") and not p.get("target_change")
                       for p in (left, right))
               for left, right in zip(rows, rows[1:])):
        return
    task["origin"] = origin
    if before["value"] <= anchor["value"] or key(rows[-1]) == key(anchor):
        return
    start, end = _stamps([before, anchor])
    original = f"{start} 的 {before['value']:g} 次降至 {end} 的 {anchor['value']:g} 次。"
    if task["kind"] == "execution":
        task["context"] = original
        return
    # A new publication may have taken the verified result as its next
    # baseline. Require its actual adjacent pair before describing a reversal.
    preceding = prior.get("preceding_record")
    if (preceding and key(preceding) == key(anchor) and key(rows[-1]) == key(prior["baseline"])
            and key(rows[-2]) == key(anchor) and not observation.get("receipt_revisions")
            and not prior.get("separate_actual") and not observation.get("baseline_revision_change")):
        resolution = {"rise": "上次回升削弱了继续下降的判断，一次变化不能确认恢复。",
                      "fall": "再次减少，支持此前回落的观察。",
                      "level": "未再减少，尚未看到回升。"}.get(task["recent_direction"], "")
        if resolution:
            task["resolution"] = resolution
            task["prompt"] = resolution + task["prompt"]
            task["context"] = original


def _checks(actions, selections):
    checks = []
    for item in actions:
        selected = selections[item["instance_id"]]
        if _state_limited(item) or selected["ambiguous"]:
            continue
        for track in selected["tracks"]:
            if task := _watch_item(item, selected, track):
                _origin_context(track, selected, task)
                task["preceding_change"] = any(
                    prior["position"] < item["position"] and selections[prior["instance_id"]]["changes"]
                    for prior in actions
                )
                checks.append(task)
    return sorted(checks, key=lambda t: (t["recent_direction"] != "fall", t["kind"] not in {"fall", "plan"},
                                        t["exercise_position"], t["set_position"]))


def _later_check(checks, first_id, focus_id, position, plan_check):
    # The priority observation can be the second exercise. Keep the first
    # record button independent, even when there is no plan change.
    for evidence in checks:
        if evidence["set_uuid"] == first_id:
            continue
        pos = evidence["set_position"]
        same = evidence["instance_id"] == focus_id
        if same and pos == position:
            return evidence, ""
        label = "" if same else evidence["label"]
        reminder = f"轮到{label}第 {pos} 组时（最近 {evidence['sequence']}），{evidence['prompt']}"
        if not same and plan_check:
            reminder += evidence["previous"]
        return evidence, reminder
    return None, ""


def _summary_alert(focus, selection, selections, action):
    state = focus.get("local_applicability") or {}
    if state.get("limitations") or state.get("pending") or state.get("candidate_permitted") is False:
        return action
    if selection["ambiguous"] or not selection["allowed"]:
        return action
    return "".join(_changes(s) for s in selections.values() if s["changes"])


def today_reading(facts, window_days):
    """Separate the current plan, the evidence scope and the next editable row."""
    actions = facts["actions"]
    if not actions:
        return {}
    observations = list(_distinct_observations(facts.get("muscle_judgments", ())))
    issues = [o for o in observations if o.get("prior_observation")]
    selections = _select_all(actions, observations)

    def has_own_limit(action):
        return any(r.get("session_exercise_id") == action["instance_id"]
                   for r in (action.get("history") or {}).get("restriction_records", ()))

    def priority(action):
        check = action.get("local_applicability") or {}
        selection = selections[action["instance_id"]]
        pending = any(o.get("prior_observation") and o["status"] == "awaiting_observation"
                      for o in selection["observations"])
        return (check.get("status") != "restricted", not has_own_limit(action), check.get("candidate_permitted") is not False,
                check.get("status") != "fatigue", not check.get("limitations"), not selection["ambiguous"],
                not selection["changes"], not selection["receipts"], not selection["falling"], not selection["outside"],
                not selection["efforts"], not pending, action["position"])

    start = min(actions, key=lambda a: a["position"])
    first = selections[start["instance_id"]]
    focus = min(actions, key=priority)
    identity = focus["instance_id"]
    target = next((target for target in facts["target_performance"]["targets"]
                   if target["target_id"] in focus["goals"]["muscle_target_ids"]), None)
    local = target or focus["recent_reading"]
    selection = selections[identity]
    primary = _primary(selection["tracks"])
    if selection["changes"]:
        position = min(selection["changes"])
    elif selection["receipts"]:
        position = min(selection["receipts"])
    elif selection["outside"] and (focus is start and 1 in selection["outside"] or not selection["falling"]):
        position = selection["outside"][0]
    elif selection["efforts"] and not selection["falling"]:
        position = min(e["set_position"] for e in selection["efforts"])
    else:
        position = primary["position"] if primary else min(selection["allowed"], default=None)

    ordered = sorted(issues, key=lambda o: (not o.get("followup"), (o.get("plan") or {}).get("position", 0), o["set_position"]))
    history = _history(ordered, facts)
    if not history:
        brief = f"近 {window_days} 天，{local['brief']}。"
    elif not any(o["exercise_id"] == focus["exercise_id"] for o in issues):
        brief = f"近 {window_days} 天，{focus['exercise_name']} {focus['recent_reading']['brief']}。"
    else:
        brief = ""
    action, reason, reassess = _today_action(focus, selection, position)
    comparison = plan_comparison(selection["comparisons"].get(position))
    opening, later, efforts, checks = None, None, [], []
    check = bool(selection["changes"] or selection["ambiguous"] or not selection["allowed"])
    changes = ""
    for other in selections.values():
        if not other["changes"] or other is selection or has_own_limit(focus):
            continue
        if selection["changes"] == other["changes"] and not other["comparisons"]:
            changes += other["label"] + _groups(other["changes"]) + "也有相同变化。"
        else:
            action += _changes(other)
    current = first["groups"][0]["current"] if first["groups"] else ""
    if has_own_limit(focus):
        current = next((g["current"] for g in selection["groups"] if g["set_position"] == position), "")
    if not _state_limited(focus):
        check |= bool(comparison and comparison["relation"] in {"below", "above"})
        if comparison and start is focus and position == first["groups"][0]["set_position"]:
            current = ""
        if not _state_limited(start) and (start is not focus or position != 1):
            opening = plan_comparison(first["comparisons"].get(1))
            if opening and (opening["relation"] in {"below", "above"} or (check and start is not focus and comparison)):
                action = first["label"] + range_text(opening, plan=_plan_text(first["plans"][1]["target"])) + action
                current = ""
                if opening["relation"] == "below":
                    action = "先核对首组安排。" + action
        if not selection["ambiguous"] and selection["allowed"]:
            checks = _checks(actions, selections)
            first_id = first["groups"][0]["set_uuid"] if first["groups"] else None
            checks.sort(key=lambda t: not (t["instance_id"] == identity and t["set_position"] == position))
            later, reminder = _later_check(checks, first_id, identity, position, check)
            if reminder:
                action += reminder
                if later["kind"] == "fall":
                    reassess = "同条件回升会削弱回落判断。哪组回升就只更新哪组。"
                    reason += "其他组有独立的同条件回落记录。"
                elif later["kind"] == "rebound":
                    reassess = "回升后再看能否保持，若又回落就核对执行和休息。"
                    reason += "另一组已有回升，仍需观察能否保持。"
                else:
                    reassess = "只在同一执行条件下核对这一组，不能替其他组作答。"
            efforts = [e for s in selections.values() for e in s["efforts"]]
            if efforts:
                action += effort_text(efforts)
                reason += "自报余力不能证明努力程度完全相同，也不改变计划。"
                if (not check and not later and all(t["qualified_segment"]["pattern"] == "recorded_equal"
                                                    for t in selection["tracks"])):
                    reassess = "同条件下余力变化若重复，再核对执行和休息，不自动改计划。"
    else:
        comparison = None
    from healthzip.workflows.observation_followup import receipt_note

    corrections = [f"{o['exercise']}第 {o['set_position']} 组，{receipt_note(o)}。"
                   for o in ordered if o.get("receipt_revisions")]
    headline = local["headline"]
    primary_task = next((task for task in checks if task["instance_id"] == identity
                         and task["set_position"] == position), None)
    if primary_task and (primary_task.get("record_delta") or primary_task.get("waiting")):
        update = primary_task.get("record_delta") or "尚无新记录"
        headline = f"{selection['label']}第 {position} 组｜{update}"
        if primary_task.get("record_delta"):
            headline += "，同条件表现待核对"
    if primary_task and primary_task.get("resolution"):
        reason = primary_task["resolution"] + reason
    if comparison and len(comparison["records"]) == 1 and len(actions) == 1:
        headline = selection["label"] + "｜一次实绩只作起点"
        if len(selection["tracks"]) == 1 and len(selection["tracks"][0]["points"]) == 1:
            brief = ""
    body = _today_body(facts, focus)
    sleep = ((facts.get("body") or {}).get("review_baselines") or {}).get("main_sleep") or {}
    if not body or sleep.get("status") != "available" or sleep.get("date") != instant(
            facts["cutoff_time"]).astimezone(ZoneInfo(facts["timezone"])).date().isoformat():
        sleep = None
    return {"version": VERSION, "headline": headline, "brief": brief, "followup": history,
            "activity": local.get("activity", ""),
            "checks": checks, "sleep": sleep, "body_summary": _body_summary(body, sleep, focus),
            "history_notice": history if any(o.get("historical_additions") for o in ordered) else "".join(corrections),
            "alert": _summary_alert(focus, selection, selections, action),
            "state": (focus.get("local_applicability") or {}).get("status"),
            "action": action, "reason": reason, "reassess": reassess, "body": body,
            "current_plan": current, "group_changes": changes,
            "groups": [g for s in selections.values() for g in s["groups"]],
            "plan_check": check, "plan_comparison": comparison, "later_observation": later,
            **({"opening_comparison": opening} if opening else {}),
            "effort_observations": efforts,
            "instance_id": identity, "set_position": position, "target_id": target["target_id"] if target else None,
            "source_question_ids": list(dict.fromkeys(o["prior_observation"]["source_id"] for o in ordered))}
