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
    range_text,
)

VERSION = "pretraining-reading-3"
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
            return text + "，顺序或前序条件改变，分开核对"
        return text + "，可比训练日不足"
    if track["qualified_start"]:
        return text + "，仅看最近可比段"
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
        title = "先看最近实绩，条件待核对" if target["historical_exercise_count"] else "尚无可比训练"
    else:
        prefix = f"{total} 项中 {count} 项可比，" if count < total else ""
        if {"rise", "fall"} <= recent and _same_scale(comparable):
            prefix += "动作分化，"
        title = prefix + "，".join(titles)
    return {"headline": f"{label}｜{title}", "brief": "。".join(details), "direction": direction}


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


def _followup(observation, tracks, *, distinguish=False):
    from healthzip.workflows.observation_followup import execution_change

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
    if status in {"baseline_ineligible", "new_record_ineligible", "baseline_not_in_current_evidence"}:
        return group + "原组或新记录受限，暂不比较" + context
    if observation.get("historical_additions"):
        # Retain the issued or requalified anchor, never pair it with
        # an addition made visible after the report.
        return f"{group} {_waiting_values(observation, {})}" + context
    if observation.get("interrupted"):
        return group + "中途更换过条件，回到原条件后另行观察" + context
    if update := observation.get("followup"):
        values = [update["before"], *(p["value"] for p in update["points"])]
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
        lines = [_followup(o, tracks, distinguish=distinguish) for o in items]
        waiting = [o for o in items if o["status"] == "awaiting_observation" and o["plan_status"] == "selected"
                   and not o.get("historical_additions")]
        pending = ""
        if waiting:
            pending = "，待观察" if len(waiting) == len(items) else "，未更新的组待观察"
        additions = [o["set_position"] for o in items if o.get("historical_additions")]
        if additions:
            affected = _groups(additions) if len(additions) != len(items) else ""
            pending += f"。{affected}签发前的补录仅作历史，不计作跟进"
        paragraphs.append(f"{name} {load_label(value, unit, basis)}，" + "，".join(lines) + pending + "。")
    return "".join(paragraphs)


def _plan_change(observation):
    if observation.get("local_change"):
        return observation["local_change"]
    changes = observation.get("plan_condition_changes") or []
    if "load_value" in changes:
        planned = observation["plan"]["targets"]["sets"][observation["set_position"] - 1]
        label = load_label(planned["load_value"], planned.get("load_unit"), planned.get("load_basis"))
        return f"计划改为{label}，按新负荷另记。"
    if "exercise_position" in changes:
        return "本场顺序已变，先核对前序安排，按新顺序另记。"
    return "器械或执行条件有变，按新条件另记。"


def _ordinary_change(action, recent):
    """A plan can differ even when no target was declared. Do not assign one."""
    plans = {row["set_uuid"]: row.get("target") or {} for row in action["original_plan"]}
    for position, track in sorted(recent.items()):
        target = plans[action["plan_work_set_ids"][position - 1]]
        point = track["points"][-1]
        old_load, planned = finite(point["recorded_load"]), finite(target.get("load_value"))
        old_unit, unit = point.get("recorded_unit"), target.get("load_unit")
        if ((unit and old_unit and unit != old_unit) or
                (target.get("load_basis") and target["load_basis"] != track["load_basis"])):
            change = "负荷单位或口径不同，先分开记录。"
        elif (old_load is not None and planned is not None and old_load != planned
              and unit and unit == old_unit and "review_physical_condition_incompatible" not in track["comparison_limitations"]):
            change = f"计划改为{load_label(planned, unit, track['load_basis'])}，按新负荷另记。"
        elif point.get("exercise_position") is not None and point["exercise_position"] != action["position"]:
            change = "动作顺序有变，按新位置另记。"
        else:
            continue
        return {"set_position": position, "local_change": change}
    return None


def _selected_tracks(action, observations):
    """Select observation subjects, never the first editable form."""
    planned = {row["set_uuid"] for row in action["original_plan"] if row.get("target")
               and row["completion_state"] in ("draft", "in_progress")}
    allowed = {i for i, uid in enumerate(action["plan_work_set_ids"], 1) if uid in planned}
    assigned = [o for o in observations if (o.get("plan") or {}).get("instance_id") == action["instance_id"]]
    facts = action["recent_reading"]
    matched = {p["series_id"] for p in facts["records"]}
    recent = {}
    for track in action["comparison_trajectories"]:
        if track["position"] not in allowed or track["series_id"] not in matched:
            continue
        prior = recent.get(track["position"])
        if not prior or instant(track["points"][-1]["occurred_at"]) > instant(prior["points"][-1]["occurred_at"]):
            recent[track["position"]] = track
    # A separate old variant must not override the latest compatible task.
    current = {track["points"][-1]["id"] for track in recent.values()}
    assigned = [o for o in assigned if o["plan_status"] != "conditions_changed"
                or o["baseline"]["id"] in current or o["set_position"] not in recent]
    changed = [o for o in assigned if o["plan_status"] == "conditions_changed"]
    ambiguous = any(o.get("plan_status") == "ambiguous_instances" and o["exercise_id"] == action["exercise_id"]
                    for o in observations)
    difference = min(changed, key=lambda o: o["set_position"], default=None)
    if not assigned and not ambiguous:
        difference = _ordinary_change(action, recent)
    return {"allowed": allowed, "tracks": list(recent.values()), "observations": assigned, "ambiguous": ambiguous,
            "changed": difference}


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
    if any(o.get("historical_additions") for o in active):
        return ("补录只作历史，核对训练时间和执行条件。", "补录训练开始于上次签发前。", "出现签发后的同条件实绩再核对。")
    if any(o["status"] in {"observed_under_changed_conditions", "descriptive_difference", "incompatible_conditions"}
           for o in active):
        return ("核对执行条件，记录实际休息和完成量。", "近期记录的执行条件有差异或待核对。", "条件一致时再对照相同组位。")
    if not relevant or not _recent(relevant):
        if relevant and "review_training_protocol_incompatible" in relevant["comparison_limitations"]:
            return ("核对节奏、努力和实际休息，留下可比起点。", "原始记录仍在，执行条件尚未确认一致。", "条件一致后再比较同一工作组。")
        if relevant and "review_interrupted_sequence" in relevant["comparison_limitations"]:
            return ("核对顺序与前序完成量，按新条件另记起点。", "近期有不可比记录。", "同条件下再有实绩才看变化。")
        return ("记录实际负荷、完成量和休息，留下可比起点。", "相同条件下的可比记录还不够。", "下次同条件下核对同一组位。")
    group = _groups([position])
    direction = _recent(relevant)
    if not _ordinary(relevant):
        return (f"按计划核对{group}的实际记录，确认单位和执行条件。", "这项任务要按原测量方式比较。",
                "只在相同条件下核对同一组，不据此改变负荷。")
    if direction == "fall":
        falling = [t["position"] for t in tracks if _recent(t) == "fall" and _ordinary(t)]
        affected = _groups(falling)
        accumulated = relevant["qualified_segment"]["trailing_decreases"] > 1
        if accumulated or any(p > 1 for p in falling):
            earlier = "前序完成量和" if max(falling) > 1 or relevant["points"][-1]["prior_completed_work_sets"] else ""
            purpose = f"重点看{affected}，核对计划范围，记录{earlier}实际休息。"
            if any(_recent(t) == "rise" and t["position"] == 1 for t in tracks):
                purpose += "不为追首组高点改变节奏。"
            reason = f"{group}连续回落。" if accumulated else f"{affected}末次回落。"
            return purpose, reason, "哪组回升就只更新哪组。反复偏低再核对其他组和近期安排。"
        return (f"看{affected}的回落是否重复，记录实际休息和动作执行。", f"{group}只看到一次回落。",
                "回到原水平会削弱持续下降的判断，若仍回落再检查前序负担。")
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
    return ("暂无表现证据支持调整，按计划常规记录即可。", "最近两次同条件实绩持平。",
            "若负荷、努力程度或任务改变，按新条件另比。")


def _today_action(action, selection, position):
    name = action["exercise_name"]
    check = action.get("local_applicability") or {}
    status = check.get("status")
    limitations = list(dict.fromkeys([*check.get("limitations", ()), *check.get("pending", ())]))
    plan = _plan_change(selection["changed"]) if selection["changed"] else ""
    if limitations or status in {"restricted", "fatigue"} or check.get("candidate_permitted") is False:
        flagged = "、".join(limitations) or {"restricted": "相关不适", "fatigue": "明显疲劳"}.get(status, "局部状态待确认")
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
        return (f"{name}，{first if status != 'conditional' else ''}{plan}先核对安排，不强行复测。",
                "本场条件和上次不同。", "只用当前条件下的实绩继续比较，另记实际调整。")
    purpose, why, reassess = _observe(selection, position)
    comparison = plan_comparison(selection["comparisons"].get(position)) if status == "conditional" else None
    if comparison:
        info = range_text(comparison)
        relation = comparison["relation"]
        relevant = next(t for t in selection["tracks"] if t["position"] == position)
        level = _recent(relevant) == "level" and all(
            p["value"] == comparison["records"][-1]["value"] for p in comparison["records"])
        if relation == "below":
            check_range = "先确认是否有意进阶，按实际完成情况记录。" if level else "先核对本场目标，不勉强追次数。"
            purpose = check_range if level else check_range + purpose
        elif relation == "above":
            purpose = "先核对本场范围，不自行加量。" + ("" if level else purpose)
        elif level:
            purpose = "" if selection["efforts"] else "按已有安排常规记录即可。"
        if relation in {"above", "ceiling", "exact"} and level:
            reassess = "只核对计划中已有的进阶条件，不据此增加目标。"
        purpose = info + purpose
    return f"{name}，{first}{purpose}", why, reassess


def _duration(minutes):
    hours, remainder = divmod(round(minutes), 60)
    return (f"{hours} 小时" if hours else "") + (f" {remainder} 分" if remainder or not hours else "")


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
    text = f"{when} {at:%H:%M} 结束的主睡眠记录为 {_duration(row['value'])}。"
    if row["status"] == "incomplete_episode":
        if row.get("episode_complete") is False:
            return text + "记录不完整，先核对睡眠时段。"
        return text + "整夜时长未知，不与此前整晚记录比较。"
    if row["status"] == "unknown_protocol":
        return text + "来源、设备或协议不明，不作个人比较。"
    if row["status"] != "available":
        return text + "同来源和协议的可比记录不足。"
    median = row["baseline_median"]
    text += f"此前同源 {row['baseline_daily_n']} 晚中位数 {_duration(median)}，不代表长期常态。"
    if (action.get("local_applicability") or {}).get("status") == "conditional":
        return text + "你自评不疲劳，结合热身感受核对安排。单晚不能判断恢复。"
    return text + "单晚读数不能判断恢复。"


def _state_limited(action):
    check = action.get("local_applicability") or {}
    return (check.get("status") != "conditional" or check.get("limitations") or check.get("pending")
            or check.get("candidate_permitted") is False)


def today_reading(facts, window_days):
    """Keep the observation target independent of the editable session rows."""
    actions = facts["actions"]
    if not actions:
        return {}
    observations = list(_distinct_observations(facts.get("muscle_judgments", ())))
    issues = [o for o in observations if o.get("prior_observation")]
    selections = {a["instance_id"]: _selected_tracks(a, observations) for a in actions}

    # No report is needed to make duplicate physical instances ambiguous.
    identities = Counter((a["exercise_id"], a["condition"].get("condition_key"),
                          canonical_hash(a["condition"].get("reference_protocol"))) for a in actions)
    for item in actions:
        selected = selections[item["instance_id"]]
        key = (item["exercise_id"], item["condition"].get("condition_key"),
               canonical_hash(item["condition"].get("reference_protocol")))
        if identities[key] > 1:
            selected["ambiguous"] = True
        selected["comparisons"] = bind_comparisons(item, selected)
        selected["efforts"] = changed_efforts(selected["comparisons"]) if not _state_limited(item) else []
        selected["outside"] = [pos for pos, evidence in selected["comparisons"].items()
                               if (plan_comparison(evidence) or {}).get("relation") in {"below", "above"}]

    def priority(action):
        check = action.get("local_applicability") or {}
        selection = selections[action["instance_id"]]
        pending = any(o.get("prior_observation") and o["status"] == "awaiting_observation"
                      for o in selection["observations"])
        return (check.get("status") != "restricted", check.get("candidate_permitted") is not False,
                check.get("status") != "fatigue", not check.get("limitations"), not selection["changed"],
                not any(_recent(t) == "fall" for t in selection["tracks"]), not selection["outside"],
                not selection["efforts"], not pending, action["position"])

    focus = min(actions, key=priority)
    identity = focus["instance_id"]
    target = next((target for target in facts["target_performance"]["targets"]
                   if target["target_id"] in focus["goals"]["muscle_target_ids"]), None)
    local = target or focus["recent_reading"]
    selection = selections[identity]
    primary = _primary(selection["tracks"])
    if primary and _recent(primary) != "fall":
        preferred = selection["outside"] or [e["set_position"] for e in selection["efforts"]]
        if preferred:
            primary = next(t for t in selection["tracks"] if t["position"] == min(preferred))
    position = (selection["changed"]["set_position"] if selection["changed"] else
                primary["position"] if primary else min(selection["allowed"], default=None))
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
    opening, later, efforts = None, None, []
    check = bool(selection["changed"] or selection["ambiguous"] or not selection["allowed"])
    if not _state_limited(focus):
        if selection["changed"]:
            comparison = None
            for item in sorted(actions, key=priority):
                if item is focus or _state_limited(item):
                    continue
                other = selections[item["instance_id"]]
                if other["changed"]:
                    action += item["exercise_name"] + _plan_change(other["changed"])
                    continue
                candidate = _primary(other["tracks"])
                if not candidate or _recent(candidate) != "fall":
                    continue
                evidence = other["comparisons"].get(candidate["position"])
                if not evidence:
                    continue
                later = evidence
                action += (f"状态如常且热身正常，轮到{item['exercise_name']}时核对第 {candidate['position']} 组，"
                           "记录前序完成量和实际休息。")
                reassess = f"{item['exercise_name']}同条件回升会削弱回落判断，只更新这一组。"
                reason += "另一动作仍有同条件回落，单独核对。"
                break
        elif comparison:
            check |= comparison["relation"] in {"below", "above"}
            # A later plan gap must not replace the answer about the opening
            # exercise. Use its own instance, load, revision and work slot.
            start = min(actions, key=lambda a: a["position"])
            first = selections[start["instance_id"]]
            if start is not focus and not _state_limited(start) and not first["changed"]:
                original = plan_comparison(first["comparisons"].get(1))
                if original and (check or original["relation"] in {"below", "above"}):
                    opening = original
                    action = start["exercise_name"] + range_text(opening) + action
        if not selection["changed"] and not selection["ambiguous"] and selection["allowed"]:
            for item in (focus, *(a for a in actions if a is not focus)):
                other = selections[item["instance_id"]]
                if not other["changed"]:
                    efforts.extend(other["efforts"])
            if efforts:
                action += effort_text(efforts)
                reason += "自报余力不能证明努力程度完全相同，也不改变计划。"
                if all(_recent(t) == "level" for t in selection["tracks"]):
                    reassess = "同条件下余力变化若重复，再核对执行和休息，不自动改计划。"
    else:
        comparison = None
    return {"version": VERSION, "headline": local["headline"], "brief": brief, "followup": history,
            "action": action, "reason": reason, "reassess": reassess, "body": _today_body(facts, focus),
            "plan_check": check, "plan_comparison": comparison, "later_observation": later,
            **({"opening_comparison": opening} if opening else {}),
            "effort_observations": efforts,
            "instance_id": identity, "set_position": position, "target_id": target["target_id"] if target else None,
            "source_question_ids": list(dict.fromkeys(o["prior_observation"]["source_id"] for o in ordered))}
