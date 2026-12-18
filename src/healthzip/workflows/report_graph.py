"""Small signed chart projection. References are scoped to the issuing report."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from os.path import commonprefix

from healthzip.analytics.report_observations import (
    load_label,
    prior_work_unknown,
    sleep_coverage,
    sleep_pair_reading,
)
from healthzip.analytics.work_set_reading import known_changes, missing_labels
from healthzip.science.contracts import canonical_hash, instant

from .observation_execution import record_delta
from .observation_followup import focused_followup
from .observation_handoff import _outcome
from .observation_prose import shared_change
from .report_attempts import restriction, restriction_events
from .report_highlights import annotate_month, qualify_highlight
from .report_reading import _parallel_values, outcome_unit_label, rir_label
from .report_synthesis import summarize
from .report_versions import GRAPH_VERSION as VERSION


def _aligned(f, week):
    if week:
        left, right = week["previous_progress"], week["current"]
        return dict(
            before=left["median"],
            after=right["median"],
            delta=week["delta"],
            windows=[[s["start"], s["end"]] for s in (left, right)],
            through=[
                (datetime.fromisoformat(s["end"]) - timedelta(microseconds=1)).date().isoformat()
                for s in (left, right)
            ],
            sizes=[left["sessions"], right["sessions"]],
            refs=left["refs"] + right["refs"],
        )
    left, right = f["reference"], f["in_period"]
    pts = [p for p in f["points"] if p["value"] is not None]
    delta = None
    if right["records"] > 1 and all(
        s["last_eligible_ref"] and not s["excluded_transitions"] and s["median"] is not None
        for s in (left, right)
    ):
        delta = right["median"] - left["median"]
    return dict(
        before=left["median"],
        after=right["median"],
        delta=delta,
        sizes=[left["sessions"], right["sessions"]],
        refs=[p["id"] for p in pts],
    )


def _restriction(before, after):
    if restriction(before) or restriction(after):
        slot = before.get("set_position")
        group = f"第 {slot} 组" if slot else "该组"
        when = before["date"][5:].replace("-", "/")
        if before["date"] == after["date"]:
            when += " " + before["local_time"]
        if restriction(before):
            if restriction(after):
                return f"上次（{when}）和本次{group}均受限，不作比较"
            return f"上次（{when}）{group}受限，这次不与上次比较"
        return f"本次{group}受限，不与上次比较"
    if instant(before["occurred_at"]) == instant(after["occurred_at"]):
        return "同刻，先后不明"
    if "outcome_series_condition_or_protocol_unknown" in after.get("limitations", ()):
        return "执行协议待核，按实记时长或距离分开看"
    if after.get("interrupted_by_missing_slot"):
        return "中间场次未记录这一组位，分段看"
    if any("repeated_session_instance" in p.get("limitations", ()) for p in (before, after)):
        return "同场有重复动作，先核对动作实例"
    if missing_labels(before) or missing_labels(after):
        changed = known_changes(before, after)

        def endpoint(point):
            when = point["date"][5:].replace("-", "/")
            if before["date"] == after["date"]:
                when += " " + point["local_time"]
            if missing_labels(point):
                return when + " 条件未确认"
            return when + (" 条件已确认" if point["comparison_eligible"] else " 单独记录")

        prefix = "、".join(changed) + "改变，" if changed else ""
        return f"{prefix}{endpoint(before)}，{endpoint(after)}，不能跨段比较"
    if before.get("exercise_position") != after.get("exercise_position"):
        if any(p.get("exercise_position") is None for p in (before, after)):
            return "动作顺序待核对"
        return "动作换序"
    if prior_work_unknown(before, after):
        return "缺组开始时刻，此前完成的组数待核对"
    if before.get("prior_completed_work_sets") != after.get("prior_completed_work_sets"):
        if any(p.get("prior_completed_work_sets") is None for p in (before, after)):
            return "此前已练的组数待核对"
        return "此前已练的组数变化"
    if before.get("load") != after.get("load"):
        return "换重"
    left, right = before.get("condition") or {}, after.get("condition") or {}
    for key, label in (
        ("equipment_instance_id", "器械"),
        ("load_basis", "负荷口径"),
        ("side", "侧别"),
        ("protocol", "协议"),
    ):
        if left.get(key) != right.get(key):
            return label + "改变"
    return "条件或记录受限"


def _label(rows, *, count=True):
    names = list(dict.fromkeys(r["name"] for r in rows))
    if len(names) == 1:
        return names[0]
    # Abbreviate a genuinely shared name suffix only in the headline.
    suffix = commonprefix([n[::-1] for n in names])[::-1]
    if len(suffix) >= 2 and all(s.strip() for s in names):
        return (("两" if len(names) == 2 else str(len(names))) + "项" if count else "") + suffix
    return "、".join(names)


def _headline(rows, mode):
    """Resolve collisions on the full task identity before abbreviating any name."""
    positions, variants = defaultdict(set), defaultdict(set)
    for r in rows:
        positions[r["exercise_id"]].add(r["position"])
        variants[r["name"], r["position"]].add(r["series_id"])
    groups = defaultdict(list)
    if mode == "month" and len(rows) > 5 and all(len(v) == 1 for v in variants.values()):
        # Keep all directions in view. Share a predicate only within a task
        # when scope, unit, complete session sequence and reading agree.
        tasks = defaultdict(lambda: defaultdict(list))
        for row in sorted(rows, key=lambda r: r["position"] or 0):
            key = (row["course"], row["unit"], tuple(row["sessions"]), row["direction"])
            tasks[row["exercise_id"], row["name"]][key].append(row["position"])
        return "，".join(
            name
            + "、".join(
                ("第 " + "、".join(map(str, slots)) + " 组" if all(slots) else "组位待确认")
                + key[0]
                for key, slots in changes.items()
            )
            for (_, name), changes in tasks.items()
        )
    for row in sorted(
        rows, key=lambda r: (len(positions[r["exercise_id"]]) == 1, r["position"] or 0)
    ):
        split = len(positions[row["exercise_id"]]) > 1
        conflict = len(variants[row["name"], row["position"]]) > 1
        if mode == "month":
            change = row["course"]
            if split and change in {"提高", "回落"}:
                change += f" {row['first']:g}→{row['last']['after']:g} {row['unit']}"
            if (
                change == "持平"
                and row["first"] is not None
                and any(len(v) > 1 for v in positions.values())
            ):
                change += f"（{len(row['refs'])} 场均为 {row['first']:g} {row['unit']}）"
        else:
            delta = row[mode]["delta"]
            if delta is None:
                change = "暂无同期对照" if mode == "aligned" else "单独记录"
                if mode == "aligned" and None not in (row[mode]["before"], row[mode]["after"]):
                    change = "两期分别统计，不判断变化"
                if mode == "last" and row[mode].get("tied"):
                    change = "末次同刻，先后不明"
            elif not delta:
                change = "持平"
            else:
                more, less = ("高", "低") if mode == "aligned" else ("多", "少")
                change = (more if delta > 0 else less) + f" {abs(delta):g} " + row["unit"]
        identity = row["series_id"] if conflict else None
        groups[
            split, row["position"], change, identity, row["unit"], tuple(row["sessions"])
        ].append(row)
    parts = []
    for (split, pos, change, variant, _, _dates), items in groups.items():
        name = items[0]["label"] if variant else _label(items, count=mode != "month" or split)
        if variant and pos != 1 and not split:
            name += f"第 {pos} 组" if pos else "（组位未确认）"
        if variant and name == items[0]["name"]:
            name += "（" + items[0]["load"] + "）"
        if not variant and (split or pos != 1):
            name += f"第 {pos} 组" if pos else "（组位未确认）"
        both = "各" if len(items) > 1 and mode != "month" and items[0][mode]["delta"] else ""
        parts.append(name + both + change)
    return "，".join(parts)


def _course(segment):
    pattern = segment["pattern"]
    if pattern == "partly_incomparable":
        return "分段看"
    if pattern == "fluctuating":
        if segment["recent_direction"] == "fall":
            return "见顶后回落"
        if segment["recent_direction"] == "rise":
            return "回升，未回高点" if segment["last"] < segment["max"] else "回升"
        return "波动后持平"
    if segment["recent_direction"] == "level" and pattern != "recorded_equal":
        return "末两次持平"
    return {"rising": "提高", "falling": "回落", "recorded_equal": "持平"}.get(pattern, "仅看记录")


_MEASURES = {
    "resting_heart_rate_bpm": "静息心率",
    "hrv_sdnn_ms": "SDNN",
    "hrv_rmssd_ms": "RMSSD",
    "STATE-FATIGUE": "自报疲劳",
}
_MISSING = {
    "conditions_not_eligible": "训练条件无法对照",
    "left_missing": "上次缺记录",
    "right_missing": "本次缺记录",
    "both_missing": "两端都缺记录",
    "same_day": "同日训练不能当作两个独立日",
    "same_observation": "同一观测不能重复配对",
    "ambiguous": "同端多条记录，不能唯一配对",
    "source_protocol_changed": "来源、协议或单位不同",
    "protocol_unknown": "协议未确认",
}


def _observation(o):
    protocol = [str(v or "") for v in o.get("source_protocol") or ()]
    return dict(
        metric=o["metric"],
        label=_MEASURES.get(o["metric"], o["metric"]),
        value=o["value"],
        unit=o.get("unit"),
        time=o.get("observed_at"),
        source=protocol[0] if protocol else "",
        protocol=protocol,
        refs=[str(o["record_ref"])],
        available_at=o.get("available_at"),
        revisions=[str(o["revision"])] if o.get("revision") is not None else [],
    )


def _annotations(body, inventory):
    """Only cite the two originals that supplied a comparison, including why it failed."""
    for item in (body["sleep"], *body["physiology"]):
        metric = item.get("metric", "main_sleep_minutes")
        label = _MEASURES.get(metric, "主睡眠")
        if label not in {"静息心率", "主睡眠", "SDNN", "RMSSD"}:
            continue
        for pair in item["pairs"]:
            a, b = pair["from_ref"], pair["to_ref"]
            unit = {"主睡眠": "分钟", "静息心率": "bpm"}.get(label, "ms")
            relation = (
                "反例"
                if pair in item["counterexamples"]
                else "对照（表现持平）"
                if pair["outcome_after"] == pair["outcome_before"]
                else "共同变化"
                if pair in item["support"]
                else "对照"
            )
            values = (sleep_pair_reading(pair) if pair.get("sleep_outcome_direction")
                      else f"{pair['body_before']:g}→{pair['body_after']:g} {unit}")
            yield dict(
                refs=[a, b],
                relation=relation,
                metric=metric,
                note=f"{pair['from_date'][5:]} 至 {pair['to_date'][5:]} · {label}{relation} {values}",
            )
        for missing in item["missing"]:
            a, b = missing["from_ref"], missing["to_ref"]
            reason = _MISSING.get(missing.get("reason"), "缺记录")
            pts = [inventory[a], inventory[b]]
            if any(o["metric"] == metric for p in pts for o in p.get("late_body", ())):
                reason = "记录晚到，训练前不可用"
            elif metric != "main_sleep_minutes":
                streams = [
                    [o for o in p.get("physiology", ()) if o["metric"] == metric] for p in pts
                ]
                if all(streams) and missing.get("reason") in {
                    "left_missing",
                    "right_missing",
                    "both_missing",
                }:
                    reason = "来源或协议不同"
            elif not any(p.get("sleep") for p in pts) and body["physiology"]:
                continue
            yield dict(
                refs=[a, b], metric=metric, note=f"{pts[1]['date'][5:]} · {label}{reason}，无法配对"
            )


def _context(points):
    if len(points) < 2:
        return "", False
    a, b = points[-2:]
    notes = []
    left, right = a.get("rest_seconds"), b.get("rest_seconds")
    if (
        left is not None
        and right is not None
        and (left != right or a.get("rest_recorded_method") != b.get("rest_recorded_method"))
    ):
        methods = {"manual": "手记", "timer": "计时器", "stopwatch": "秒表"}
        old, new = (methods.get(p.get("rest_recorded_method"), "实记") for p in (a, b))
        notes.append(f"{old}休息 {left:g}→{new if new != old else ''}{right:g} 秒")
    if a["value"] == b["value"]:
        start = len(points) - 2
        while start and points[start - 1]["value"] == b["value"]:
            start -= 1
        points = points[start:]
    effort = [
        p.get("rir")
        if not p.get("rir_interval") and p.get("rir_qualifier") in (None, "exact")
        else None
        for p in points
    ]
    if None in effort or (len(effort) > 2 and len(set(effort[:-1])) == 1):
        effort = effort[-2:]
    less = False
    if None not in effort and effort[-2] != effort[-1]:
        notes.append("自报余力 " + "→".join(f"{v:g}" for v in effort) + " 次")
        less = effort[-1] < effort[-2] and b["value"] > a["value"] and b["unit"] == "repetitions"
        if less:
            notes.append("次数增加，同时自报余力减少。下次核对相近努力程度下能否保持")
    return "，".join(notes), less


def _mark(point):
    row = {
        k: point.get(k)
        for k in (
            "exercise",
            "exercise_id",
            "completion_state",
            "rpe",
            "rpe_scale",
            "set_started_at",
            "prior_completed_work_sets",
            "raw_stop_reason",
            "stop_reason",
            "actual_label",
            "rir_qualifier",
            "rir_interval",
            "rest_planned",
            "rest_inferred",
            "session_id",
            "session_exercise_id",
            "revision",
            "date",
            "local_time",
            "occurred_at",
            "available_at",
            "value",
            "set_position",
            "rest_seconds",
            "rest_recorded_method",
            "exercise_position",
            "load_unit",
            "load_basis",
            "source_event_id",
            "body_mass_kg", "plan_revision", "planned_reps_min", "planned_reps_max",
            "planned_load", "planned_load_unit", "planned_load_basis",
            "comparison_eligible",
            "pain_flag",
            "quality",
        )
    }
    row.update(
        missing=missing_labels(point),
        side=(point.get("condition") or point).get("side"),
        equipment_instance_id=(point.get("condition") or point).get("equipment_instance_id"),
        load_value=point.get("load"),
        condition_id=canonical_hash({k: (point.get("condition") or {}).get(k) for k in (
            "side", "equipment_instance_id", "settings", "definition_version",
            "repetition_semantics", "measurement_mode", "rom_protocol", "load_basis",
        )}),
        rest_protocol=((point.get("condition") or {}).get("protocol") or {}).get("rest_protocol")
        if isinstance((point.get("condition") or {}).get("protocol"), dict) else None,
        rir_label=rir_label(point) if point.get("rpe") is None else f"RPE {point['rpe']:g}",
        status=point.get("status") or restriction(point),
        observations=[
            _observation(o) for o in point.get("physiology", ()) if o["metric"] in _MEASURES
        ],
        load=load_label(point.get("load"), point.get("load_unit"), point.get("load_basis")),
        unit=outcome_unit_label(point["unit"]),
        rir=point.get("rir") if not point.get("rir_interval") else None,
    )
    return row


def _moment(point, when=None):
    return point["exercise_id"], point["set_position"], instant(when or point["occurred_at"])


def _row(f, points, week, inventory, sleep, paired, moments):
    segment = f["in_period"]
    summary = _aligned(f, week)
    last = dict(before=None, after=segment["last"], delta=None, refs=[points[-1]["id"]], reason="")
    if segment["latest_ref"] is None or len(moments[_moment(points[-1])]) > 1:
        at = instant(points[-1]["occurred_at"])
        refs = [p["id"] for p in points if instant(p["occurred_at"]) == at]
        last.update(tied=True, tied_refs=refs, refs=refs, after=None, reason="同刻，先后不明")
    elif week:
        if week["latest_variant"] and (pair := week["pair"]):
            last.update(
                before=pair["before"],
                after=pair["after"],
                delta=pair["delta"],
                refs=[pair["from_ref"], pair["to_ref"]],
            )
        elif week["stopped_ref"] in inventory:
            prev = inventory[week["stopped_ref"]]
            last["reason"] = _restriction(prev, points[-1])
            # A neighbouring instance explains a barrier. It is not this
            # equipment's or this side's previous set.
            if not any(
                "repeated_session_instance" in p.get("limitations", ()) for p in (prev, points[-1])
            ):
                last["refs"].insert(0, prev["id"])
                if (week["latest_variant"] and not points[-1].get("previous_uncertain")
                        and prev["unit"] == points[-1]["unit"] and prev["exercise_id"] == points[-1]["exercise_id"]
                        and prev.get("set_position") == points[-1].get("set_position")
                        and (missing_labels(prev) or missing_labels(points[-1]))):
                    last.update(before=prev["value"], descriptive=True,
                                previous_load=load_label(prev["load"], prev["load_unit"], prev["load_basis"]))
        else:
            last.update(reason="缺少同条件的相邻记录" if week["latest_variant"] else "此前条件，另看")
    # A displayed endpoint is not a licence to compute a difference.
    last["display_before"] = last["before"]
    if week and len(last["refs"]) == 2 and not last.get("tied"):
        previous = inventory[last["refs"][0]]
        current = points[-1]
        if (not current.get("previous_uncertain") and previous["exercise_id"] == current["exercise_id"]
                and previous.get("set_position") == current.get("set_position")
                and previous["unit"] == current["unit"]):
            last.update(display_before=previous["value"], previous_load=load_label(
                previous.get("load"), previous.get("load_unit"), previous.get("load_basis")))
            if week["latest_variant"] and (
                last["delta"] is not None
                or (week["barrier"] == "prior_work" and week["prior_work_unknown"])
            ):
                # Raw counts can be read even when prior work cannot be checked.
                # Do not populate either comparison delta or the median sample.
                if change := record_delta(previous, current):
                    last["record_change"] = change
                    last["recorded_delta"] = current["value"] - previous["value"]
    body = week["body"] if week else f["body"]
    pairs = [[p["from_ref"], p["to_ref"]] for p in body["sleep"]["pairs"]]
    # A visible single night remains useful even when the other endpoint is absent.
    annotations = list(_annotations(body, inventory))
    scope_refs = last["refs"] if week else [p["id"] for p in points]
    for ref in dict.fromkeys([*scope_refs, *(ref for item in annotations for ref in item["refs"])]):
        sources = inventory[ref].get("sleep") or ()
        if len(sources) == 1:
            source = sources[0]
            episode = source.get("episode_id") or "|".join(source["record_refs"])
            sleep[episode] = dict(
                minutes=source["minutes"],
                ended_at=source.get("ended_at"),
                available_at=source.get("available_at"),
                refs=source["record_refs"],
                revisions=source.get("revisions"),
                protocol=source.get("protocol"),
            )
            paired[ref] = episode
    stops = {
        e["to_ref"]: _restriction(inventory[e["from_ref"]], inventory[e["to_ref"]])
        for e in segment["excluded_transitions"]
    }
    break_refs = {e["to_ref"]: e["from_ref"] for e in segment["excluded_transitions"]}
    break_groups = {}
    for point in points:
        ref = point["id"]
        peers = moments[_moment(point)]
        prior_at = point.get("previous_actual_time")
        predecessors = moments.get(_moment(point, prior_at), ()) if prior_at else ()
        if len(peers) > 1 or len(predecessors) > 1:
            # A group of simultaneous records cannot be reduced to one end of an edge.
            break_refs.pop(ref, None)
            if len(peers) > 1:
                stops[ref] = restriction(point) or "同刻，先后不明"
                break_groups[ref] = peers
            else:
                stops[ref] = "上次有同刻记录，不能任选一条比较"
                break_groups[ref] = [*predecessors, ref]
                if point is points[-1] and week:
                    last.update(reason=stops[ref], evidence_refs=break_groups[ref])
            continue
        prior = inventory.get(point.get("previous_actual_ref"))
        # A prior-period set can interrupt a comparison without becoming
        # an event in this period. Retain the actual predecessor in both cases.
        if prior and (
            prior["phase"] == "in_period" and prior["series_id"] != point["series_id"]
            or restriction(prior) or restriction(point)
        ):
            stops[point["id"]] = _restriction(prior, point)
            break_refs[point["id"]] = prior["id"]
        if "ambiguous_time" in point.get("limitations", ()) and not restriction(point):
            stops[point["id"]] = "同刻，先后不明"
    if not week and f.get("prior_work_unknown"):
        for before, after in zip(points, points[1:]):
            if prior_work_unknown(before, after):
                stops.setdefault(after["id"], _restriction(before, after))
                if after["id"] not in break_groups:
                    break_refs.setdefault(after["id"], before["id"])
    break_details = {}
    for ref, reason in stops.items():
        refs = break_groups.get(ref) or ([break_refs[ref], ref] if ref in break_refs else [ref])
        break_details[ref] = dict(
            refs=refs, restricted_refs=[i for i in refs if restriction(inventory[i])], reason=reason
        )
    course = _course(segment)
    if not week and segment["pattern"] == "fluctuating" and segment["recent_direction"] == "rise":
        rise = segment["recent"]
        values = [rise[0]["before"], *(edge["after"] for edge in rise)]
        course = f"末段连续 {len(rise)} 次回升" if len(rise) > 1 else "末次回升"
        if segment["last"] < segment["max"]:
            course += "，未回高点"
        if len(values) <= 6:
            course += " " + "→".join(f"{v:g}" for v in values) + " " + outcome_unit_label(f["unit"])
    if stops:
        summary["delta"] = None
        course = "分段看"
        if segment["recent"]:
            first, last_pair = segment["recent"][0], segment["recent"][-1]
            course = f"分段看，最近 {first['before']:g}→{last_pair['after']:g} {outcome_unit_label(f['unit'])}"
    if last.get("tied"):
        course = "末次同刻，先后不明"
    elif points[-1]["id"] in break_groups and segment["last"] is not None:
        course = f"末次 {segment['last']:g} {outcome_unit_label(f['unit'])}，前次同刻，分开看"
    run = week["recent"] if week else segment["recent"]
    chain = [inventory[run[0]["from_ref"]], *(inventory[p["to_ref"]] for p in run)] if run else []
    context, less = _context(chain)
    for message in annotations:
        message["note"] = f["display_exercise"] + " · " + message["note"]
    return dict(
        exercise_id=f["exercise_id"],
        series_id=f["series_id"],
        first=segment["first"],
        sessions=[p["session_id"] for p in points],
        direction=week["direction"] if week else segment["recent_direction"],
        context=context,
        less_reserve=less,
        rest_changed=len(chain) > 1
        and all(p.get("rest_seconds") is not None for p in chain[-2:])
        and any(
            chain[-1].get(k) != chain[-2].get(k) for k in ("rest_seconds", "rest_recorded_method")
        ),
        coverage=body["sleep"]["coverage"],
        unconfirmed=f.get("unconfirmed", []),
        changed=f.get("recorded_changes", []),
        evidence=annotations,
        name=f["exercise"],
        label=f["display_exercise"]
        + {"left": " · 左侧", "right": " · 右侧"}.get(
            (points[-1].get("condition") or {}).get("side"), ""
        ),
        position=f["set_position"],
        unit=outcome_unit_label(f["unit"]),
        load=load_label(f["load"], f.get("load_unit"), f.get("load_basis")),
        aligned=summary,
        last=last,
        refs=[p["id"] for p in points],
        course=course,
        not_sustained=bool(
            not week
            and (summary["delta"] or 0) > 0
            and segment["last_eligible_ref"] == segment["latest_ref"]
            and segment["last"] is not None
            and segment["last"] <= summary["before"]
        ),
        breaks=stops,
        break_refs=break_refs,
        break_details=break_details,
        break_groups=break_groups,
        recent_refs=[p["id"] for p in chain] if not week else [],
        # Monthly segments may describe raw counts even when start times
        # are missing. Such an edge cannot support a same-condition claim.
        recorded_edges=[[t["from_ref"], t["to_ref"]] for t in segment["transitions"]] if not week else [],
        qualified_edges=[[t["from_ref"], t["to_ref"]] for t in segment["transitions"]
                         if t["to_ref"] not in stops
                         and not prior_work_unknown(inventory[t["from_ref"]], inventory[t["to_ref"]])]
                        if not week else [],
        peaks=[] if stops or segment["ambiguous_refs"] else segment["max_refs"],
        pairs=pairs,
        ambiguous=segment["ambiguous_refs"],
    )


def _layout_tracks(rows, marks):
    """Only combine identical same-session sequences of eligible tasks."""
    tracks = defaultdict(list)
    for i, r in enumerate(rows):
        pts = [marks[ref] for ref in r["refs"]]
        if (
            len(pts) > 1
            and not r["breaks"]
            and not r.get("attempt_refs")
            and not r["ambiguous"]
            and r["position"]
            and all(p["comparison_eligible"] and p["value"] is not None for p in pts)
        ):
            key = (
                r["unit"],
                r["position"],
                tuple((p["session_id"], p["date"], p["value"]) for p in pts),
            )
        else:
            key = (i,)
        tracks[key].append(i)
    return list(tracks.values())


def _guide(rows, facts, actions, scope, weekly, focus):
    """Short form for an unrestricted follow-up on like-for-like falls."""
    if focus != "execution" or any(row["breaks"] or row.get("followup") for row in rows):
        return {}
    items = [a for a in actions if a["target_id"] == scope["target_id"]]
    if any(
        a["status"] != "awaiting_observation"
        or a["plan_status"] != "not_selected"
        or a.get("historical_additions")
        or a.get("baseline_revision_change")
        for a in items
    ):
        return {}
    current = [facts[sid] for sid in scope["series_ids"]]
    if any(f.get("order_changed") or f.get("condition_split") for f in current):
        return {}
    directions = [
        f["week"]["direction"] if weekly else f["in_period"]["recent_direction"] for f in current
    ]
    falling = [r for r, d in zip(rows, directions, strict=True) if d == "fall"]
    if (
        not falling
        or not set(directions) <= {"level", "fall"}
        or len({r["position"] for r in rows}) > 1
        or len({r["name"] for r in rows}) != len(rows)
    ):
        return {}
    if weekly and any(f["week"]["barrier"] or not f["week"]["pair"] for f in current):
        return {}
    if any(a.get("prior_observation") for a in items) and weekly:
        return {}
    guide = {
        "next": f"看{_label(falling)}能否回升，记下实际休息。",
        "safety": "有安排、状态如常且热身正常再对照。不适或明显疲劳先调整。",
        "change": "哪项回升，就减弱对那项持续回落的判断。"
        if len(falling) > 1
        and all(
            len(f["week"]["recent"]) >= 2 if weekly else f["in_period"]["trailing_decreases"] >= 2
            for f, d in zip(current, directions, strict=True)
            if d == "fall"
        )
        else "同条件回升会减弱回落的判断。",
    }
    if not weekly:
        guide["next"] = f"看{_label(falling)}能否回升并保持，不追高点。"
        guide["change"] = "记录实际休息，回升的组单独更新。"
    paired = [
        (f["week"] if weekly else f)["body"]["sleep"]
        for f, d in zip(current, directions, strict=True)
        if d == "fall"
    ]
    if any(item["coverage"]["paired_falls"] < item["coverage"]["falls"] for item in paired):
        return guide
    if not paired or not all(item["pairs"] and not item["support"] for item in paired):
        return guide

    def signature(item):
        return [
            (
                p["from_date"],
                p["to_date"],
                p["body_before"],
                p["body_after"],
                p["body_refs"],
                p["outcome_before"],
                p["outcome_after"],
                p["outcome_unit"],
            )
            for p in item["pairs"]
        ]

    first = paired[0]
    if not all(signature(item) == signature(first) for item in paired):
        return guide
    last = first["pairs"][-1]
    if weekly and last["body_before"] == last["body_after"]:
        guide["sleep"] = "两次一样长，少睡解释不了这次回落。"
    if not weekly:
        counter = next(
            (
                p
                for p in first["counterexamples"]
                if p["outcome_after"] > p["outcome_before"] and p["body_after"] < p["body_before"]
            ),
            None,
        )
        declines = [p for p in first["pairs"] if p["outcome_after"] < p["outcome_before"]]
        if (
            counter
            and declines
            and all(p["body_after"] == p["body_before"] == last["body_after"] for p in declines)
        ):
            guide["sleep"] = (
                f"{int(counter['to_date'][-2:])} 日睡了 {counter['body_after'] / 60 // 1:g} 小时 {counter['body_after'] % 60:g} 分，"
                f"反而从 {counter['outcome_before']:g} 增至 {counter['outcome_after']:g} {outcome_unit_label(counter['outcome_unit'])}。"
                f"{len(declines)} 次回落均有对照，睡眠没有缩短。"
            )
    return guide


def project(targets, facts, inventory, actions, weekly, focus, *, preferred=()):
    """One record per visible UUID, one episode per paired sleep. No database lookups."""
    if not targets:
        return None
    marks, sleep, paired, scopes = {}, {}, {}, []
    questions = {(a["target_id"], a["series_id"]): a for a in actions if a.get("prior_observation")}
    for target in targets:
        rows = []
        moments = defaultdict(list)
        for sid in target["series_ids"]:
            for p in facts[sid]["points"]:
                if p["phase"] == "in_period":
                    moments[_moment(p)].append(p["id"])
        for sid in target["series_ids"]:
            f = facts[sid]
            points = [p for p in f["points"] if p["phase"] == "in_period"]
            row = _row(f, points, f["week"] if weekly else None, inventory, sleep, paired, moments)
            question = questions.get((target["target_id"], sid))
            previous = (question or {}).get("followup") or {}
            refs = [*row["refs"], *row["last"]["refs"], *row["aligned"]["refs"]]
            refs.extend(row["break_refs"].values())
            refs.extend(ref for e in row["evidence"] for ref in e["refs"])
            original = (previous.get("from_ref") or {}).get("id")
            if original in inventory:
                history = [
                    p["id"]
                    for p in previous.get("history", previous.get("points", ()))
                    if p["id"] in inventory
                ]
                if history:
                    row["followup"] = dict(
                        refs=[original, *history],
                        status=question["status"],
                        note=_outcome(question, monthly=False).lstrip("，"),
                        source=question["prior_observation"].get("source_id"),
                    )
                    refs.extend(row["followup"]["refs"])
            for ref in refs:
                if ref not in marks:
                    marks[ref] = _mark(inventory[ref])
            if f.get("device_label"):
                for ref in row["refs"]:
                    marks[ref]["device_label"] = f["device_label"]
            rows.append(row)
        if not rows:
            continue
        in_period = [marks[ref] for r in rows for ref in r["refs"]]
        dates = sorted({p["date"] for p in in_period})
        end = max(key[-1] for key in moments)
        latest_tied_refs = [ref for key, ids in moments.items() if key[-1] == end and len(ids) > 1 for ref in ids]
        modes = ("last", "aligned") if weekly else ("month",)
        pending = []
        waiting = {}
        known_focus = any(a["prior_observation"].get("was_focus")
                          for (tid, _), a in questions.items() if tid == target["target_id"])
        for (tid, sid), action in questions.items():
            if tid != target["target_id"]:
                continue
            prior = action["prior_observation"]
            if (known_focus and not prior.get("was_focus") and action["status"] == "awaiting_observation"
                    and not any(action.get(k) for k in ("historical_additions", "baseline_revision_change", "receipt_revisions", "new_actuals", "stopped_refs"))):
                continue
            anchor = prior["baseline"]
            if sid in target["series_ids"] and any(
                r.get("followup")
                for r in rows
                if r.get("followup", {}).get("source") == prior.get("source_id")
                and anchor["id"] in r["followup"]["refs"]
            ):
                continue
            refs = []
            for pt in [
                prior.get("preceding_record") or {},
                anchor,
                *prior.get("history", ()),
                *(c["current"] for c in action.get("receipt_revisions", ())),
                *action.get("new_actuals", ()),
                *action.get("historical_additions", ()),
            ]:
                if pt.get("id") in inventory and pt.get("revision") == inventory[pt["id"]].get(
                    "revision"
                ):
                    refs.append(pt["id"])
                    marks.setdefault(pt["id"], _mark(inventory[pt["id"]]))
            label = f"{action['exercise']}第 {action['set_position']} 组"
            note = _outcome(action, monthly=not weekly).lstrip("，")
            if action.get("receipt_revisions") or (prior.get("was_focus") and prior.get("separate_actual")):
                pending.append(dict(label=label, refs=list(dict.fromkeys(refs)), note=note, series_id=sid,
                                    receipt=True, revised=bool(action.get("receipt_revisions"))))
                continue
            if (
                action["status"] == "awaiting_observation"
                and not action.get("historical_additions")
                and not action.get("baseline_revision_change")
                and not action.get("new_actuals")
            ):
                if (not weekly and prior.get("was_focus") and sid not in target["series_ids"]
                        and not prior.get("separate_actual") and not action.get("stopped_refs")
                        and anchor["id"] in refs):
                    stamp = anchor["date"][5:].replace("-", "/")
                    pending.append(dict(label=label, refs=refs, prominent=True, waiting=True,
                                        note=f"前次依据为 {stamp} 的原组，仍待新的实际记录。按计划再观察，无需补练。"))
                    continue
                key = (prior.get("source_id"), prior.get("cutoff_time"))
                evidence, groups = waiting.setdefault(key, ([], defaultdict(list)))
                evidence.extend(refs)
                groups[note].append(label)
            else:
                pending.append(dict(label=label, refs=list(dict.fromkeys(refs)), note=note))
        only_waiting = all(item.get("receipt") or item.get("waiting") for item in pending)
        for (source, cutoff), (refs, groups) in waiting.items():
            pending.append(
                dict(
                    source=source,
                    cutoff_time=cutoff,
                    label="此前关注" + (" · 截至 " + cutoff[:10] if cutoff else ""),
                    refs=list(dict.fromkeys(refs)),
                    note="。".join(
                        "、".join(labels) + "，" + note for note, labels in groups.items()
                    ),
                )
            )
        guide = (
            _guide(rows, facts, actions, target, weekly, focus)
            if len(targets) == 1 and only_waiting
            else {}
        )
        observations = [
            marks[i] for r in rows for i in (r["last"]["refs"] if weekly else r["refs"])
        ]
        heart = any(
            o["metric"] == "resting_heart_rate_bpm" for p in observations for o in p["observations"]
        )
        has_sleep = any(
            ref in paired for r in rows for ref in (r["last"]["refs"] if weekly else r["refs"])
        )
        labels = (["主睡眠"] if has_sleep else []) + (["静息心率"] if heart else [])
        partial_body = False
        if not weekly and (has_sleep or not heart):
            partial = defaultdict(list)
            for row, sid in zip(rows, target["series_ids"], strict=True):
                if note := sleep_coverage(facts[sid]["body"]["sleep"]):
                    partial[note].append(row)
            if partial and heart and has_sleep:
                # Keep the heart-rate conclusion. Name each distinct exposure
                # window rather than pooling groups with missing sleep endpoints.
                guide["sleep_coverage"] = " ".join(
                    "、".join(r["label"] for r in affected) + "：" + note
                    for note, affected in partial.items()
                )
                partial_body = True
            elif partial and not heart and len(partial) == 1:
                note, affected = next(iter(partial.items()))
                if any(r["coverage"]["falls"] and r not in affected for r in rows):
                    note = "、".join(r["label"] for r in affected) + "：" + note
                guide["sleep"] = note
                partial_body = has_sleep
        if (
            only_waiting
            and not any(r.get("followup") for r in rows)
            and all(
                a["plan_status"] in {"selected", "not_selected"}
                for a in actions
                if a["target_id"] == target["target_id"]
            )
        ):
            split = [
                r
                for r in rows
                if r["direction"] == "fall"
                and any(
                    o["exercise_id"] == r["exercise_id"]
                    and o["position"] != r["position"]
                    and o["direction"] == "rise"
                    for o in rows
                )
            ]
            if (
                split
                and len({r["position"] for r in split}) == 1
                and not any(r["breaks"] for r in split)
            ):
                guide["next"] = (
                    f"按计划顺序记录，轮到{_label(split)}第 {split[0]['position']} 组时，核对实际休息和动作执行。"
                )
                guide["change"] = "同条件下哪组回升，就单独更新那一组。"
            important = [
                r for r in rows if r["context"] and (r["rest_changed"] or r["less_reserve"])
            ]
            if important and focus in {"execution", "missing"} and len(important) <= 3:
                guide["execution_change"] = True
                guide["next"] = (
                    "。".join(r["label"] + " · " + r["context"] for r in important) + "。"
                )
                if not all(r["less_reserve"] for r in important):
                    guide["next"] += "下次按相近的执行条件分别核对。"
                guide["change"] = "自报余力只作参考。条件不同，先保留实际次数。"
        titles = {m: _headline(rows, m) for m in modes}
        missing = [r for r in rows if r["unconfirmed"]]
        if missing and len(missing) < len(rows):
            # Summarize unknowns once per exercise and position. Preserve
            # separate signed tracks and the identity of every known variant.
            known = [r for r in rows if not r["unconfirmed"]]
            groups = defaultdict(list)
            for row in missing:
                groups[row["exercise_id"], row["name"], row["position"]].extend(row["refs"])
            notes = []
            for (exercise, name, slot), ids in groups.items():
                label = f"第 {slot} 组" if slot else "组位待确认"
                last = max((marks[ref] for ref in ids), key=lambda p: instant(p["occurred_at"]))
                date = last["date"][5:].replace("-", "/")
                sessions = len({marks[ref]["session_id"] for ref in ids})
                notes.append(f"{name}{label} {date} 条件未确认" + (f"（共 {sessions} 场待确认）" if sessions > 1 else ""))
                for row in known:
                    if (row["exercise_id"], row["position"]) != (exercise, slot):
                        continue
                    prev = marks[row["refs"][-1]]
                    if instant(last["occurred_at"]) <= instant(prev["occurred_at"]):
                        continue
                    if not weekly:
                        steps = facts[row["series_id"]]["in_period"]["recent"]
                        if steps:
                            day = prev["date"][5:].replace("-", "/")
                            row["course"] = f"截至 {day} 已确认段 {steps[0]['before']:g}→{steps[-1]['after']:g} {row['unit']}"
            for mode in modes:
                titles[mode] = "。".join([_headline(known, mode), *notes])
        if all(r["unconfirmed"] for r in rows):
            titles = {m: _label(rows, count=False) + " · 仅看实记，条件待确认" for m in modes}
            needs = list(dict.fromkeys(text for r in rows for text in r["unconfirmed"]))
            guide.update(next="下次先确认" + "、".join(needs[:2]) + "，也可以直接记录实际完成量。",
                         change="确认后从本次起比较，不追认以前的记录。")
        scopes.append(
            dict(
                partial_body=partial_body,
                restrictions=restriction_events([inventory[i] for r in rows for i in r["refs"]]),
                latest_tied_refs=latest_tied_refs,
                body_label="、".join(labels),
                label=target["label"],
                target_id=target["target_id"],
                rows=rows,
                pending=pending,
                tracks=_layout_tracks(rows, marks),
                guide=guide,
                sessions=len({p["session_id"] for p in in_period}),
                dates=dates,
                titles=titles,
            )
        )
        if not weekly:
            if common := shared_change([facts[sid] for sid in target["series_ids"]]):
                titles["month"] = common
            annotate_month(scopes[-1], facts, focus)
            if transition := scopes[-1].get("order"):
                titles["month"] = transition["title"]
        selected = [a for a in actions if a["target_id"] == target["target_id"]
                    and (target["target_id"] is not None or a["series_id"] in target["series_ids"])]
        if preferred:
            ranks = {s: i for i, s in enumerate(preferred)}
            selected.sort(key=lambda a: ranks.get(a["series_id"], len(preferred)))
        detail = focused_followup(selected, inventory) if weekly else None
        if detail:
            for ref in (*detail["refs"], *detail["origin_refs"]):
                marks.setdefault(ref, _mark(inventory[ref]))
        summarize(scopes[-1], facts, inventory, marks, selected, weekly, detail)
        if not weekly:
            qualify_highlight(scopes[-1], inventory)
            if transition := scopes[-1].get("order"):
                moved = transition.get("series_ids") or [transition["series_id"]]
                related = []
                for item in scopes[-1]["progress"]:
                    group = [r for r in rows if r["exercise_id"] == item["exercise_id"]]
                    other = [r for r in group if r["series_id"] not in moved]
                    if other:
                        text = ((item["title"] + "。" + item["short_note"]).rstrip("。")
                                if len(other) == len(group) else _headline(other, "month"))
                        refs = item["refs"] if len(other)==len(group) else [u for r in other for u in r["refs"]]
                        related.append(dict(text=text, refs=refs, series_ids=[r["series_id"] for r in other]))
                transition["companions"] = related
                transition["others"] = "。".join(c["text"] for c in related)
        # The latest recorded set may still be an unresolved receipt from
        # another period. Keep it visible even when a different task is active.
        shown = (scopes[-1].get("followup_focus") or {}).get("series_id")
        pending[:] = [item for item in pending if not (item.get("receipt") and item["series_id"] == shown)]
        for item in pending:
            if item.get("receipt"):
                item["prominent"] = item["revised"] or any(
                    marks[a]["value"] != marks[b]["value"] for a, b in zip(item["refs"], item["refs"][1:]))
    for ref, night in paired.items():
        if ref in marks:
            marks[ref]["night"] = night
    return dict(version=VERSION, scopes=scopes, marks=marks, sleep=sleep) if scopes else None


def _weekly_table(rows, marks):
    """Show repetitions side by side only within one unambiguous pair of instances."""
    if len(rows) < 2 or any(not row["last"].get("record_change") for row in rows):
        return []
    tasks = {
        tuple((marks[ref]["session_id"], marks[ref]["session_exercise_id"],
               marks[ref]["exercise_id"], marks[ref]["side"], marks[ref]["load"])
              for ref in row["last"]["refs"])
        for row in rows
    }
    positions = {row["position"] for row in rows}
    if len(tasks) != 1 or len(positions) != len(rows) or None in positions:
        return []
    return [row["series_id"] for row in sorted(rows, key=lambda row: row["position"])]


def _month_proof(scope, primary):
    # For redistribution the evidence is a vector at *both* ends. For a
    # change of direction the contiguous run, including the turn, is needed.
    if scope.get("synthesis") in {"progress", "distribution"} and not scope.get("highlight"):
        return [ref for item in scope["progress"] for ref in item["refs"]]
    if scope.get("order"):
        return scope["order"]["refs"]
    vectors = list(scope.get("highlight", {}).get("refs", ()))
    for table in scope.get("tables", ()):
        if "delta" in table and any(primary.intersection(entry["refs"]) for entry in table["rows"]):
            start, end = table["rows"][0], table["rows"][-1]
            vectors.extend([*start["refs"], *end["refs"]])
    for row in scope["rows"]:
        if primary.intersection(row["refs"]):
            vectors.extend(row["recent_refs"])
    return [*vectors, *scope["action_refs"]]


def bind_evidence(graph, evidence, links, weekly):
    """Keep the exact issued pair (including metric and series) ahead of other records."""
    marks = graph["marks"]
    for scope in graph["scopes"]:
        rows = {row["series_id"]: row for row in scope["rows"]}
        selected = []
        for idx in links["body"]:
            entry = evidence[idx]
            if entry["series_id"] not in rows or entry["target_id"] != scope["target_id"]:
                continue
            if not all(ref in marks for ref in entry["refs"]):
                continue
            selected.append({key: entry[key] for key in ("series_id", "metric", "refs", "text")})
        scope["body_pairs"] = selected
        refs = [ref for pair in selected for ref in pair["refs"]]
        primary = set(scope["action_refs"])
        # A missing pair has no index. Keep the appropriate endpoints visible,
        # without claiming an unrelated observation supplied the missing night.
        if not refs:
            refs = [
                ref for row in rows.values() for item in row["evidence"]
                if primary.intersection(item["refs"]) for ref in item["refs"]
            ]
        proofs = scope["proofs"] = {"body": list(dict.fromkeys(refs or scope["action_refs"]))}
        if weekly:
            scope["week_table"] = _weekly_table(scope["rows"], marks)
            # Only a 1:1 sample can share the latest pair's exact reason.
            # A wider window has its own membership and comparison criteria.
            if all(
                r["aligned"]["sizes"] == [1, 1] and r["aligned"]["delta"] is None
                and r["aligned"]["refs"] == r["last"]["refs"] and r["last"]["reason"]
                and len(set(r["sessions"])) == 1
                for r in rows.values()
            ) and (scope["week_table"] or len(rows) == 1):
                group = list(rows.values())
                subject = group[0]["name"] + f"的 {len(group)} 个工作组" if len(group) > 1 else group[0]["label"]
                scope["titles"]["aligned"] = subject + "两期各有 1 场记录"
                reason = "、".join(dict.fromkeys(r["last"]["reason"] for r in group))
                scope["notes"]["aligned"] = f"{reason}。两期分别统计，不比较中位数。"
                scope["parallel_medians"] = True
            cited = set(scope["finding_refs"]["last"])
            proofs["last"] = [ref for ref in scope["action_refs"] if ref in cited]
            if scope.get("followup_focus", {}).get("after", 0) is None:
                proofs["last"] = scope["finding_refs"]["last"]
            proofs["aligned"] = list(dict.fromkeys(
                ref for row in rows.values()
                if primary.intersection(row["last"]["refs"]) for ref in row["aligned"]["refs"]
            ))
        else:
            cited = set(scope["finding_refs"]["month"])
            # A restricted set need not belong to the latest eligible run.
            # Open its actual source before the rest of the signed evidence.
            events = [item["ref"] for item in scope.get("restrictions", ())]
            proofs["month"] = list(dict.fromkeys(
                ref for ref in [*events, *_month_proof(scope, primary)] if ref in cited
            ))


def graph_lines(graph, weekly):
    """Text equivalent of the signed visual including historical median membership."""
    from html import escape

    def cell(value):
        return escape(str(value)).replace("|", r"\|").replace("\n", " ")

    def show(value, unit):
        return f"{value:g} {unit}" if value is not None else "未记录"

    if not graph:
        return []
    lines = ["", "### 图表数据与比较样本", ""]
    marks = graph["marks"]
    for scope in graph["scopes"]:
        lines.extend(
            [
                cell(scope["label"]) + " · " + cell(scope["titles"]["last" if weekly else "month"]),
                "",
                "|动作与工作组|口径|比较|参照|本期|差值|",
                "|---|---|---|---|---|---|",
            ]
        )
        for row in scope["rows"]:
            name = cell(row["name"]) + f"／{row['position']}"
            unit = cell(row["unit"])
            for field in ["last", "aligned"] if weekly else ["aligned"]:
                pair = row[field]
                delta = pair["delta"]
                title = (
                    "比上次"
                    if field == "last"
                    else ("上周同期中位数" if weekly else "历史与本月中位数")
                )
                if "sizes" in pair:
                    title += f"（{pair['sizes'][0]}、{pair['sizes'][1]} 场）"
                diff = f"{delta:+g} {unit}" if delta is not None else "不作比较"
                current = show(pair["after"], unit)
                if pair.get("tied"):
                    values = _parallel_values([marks[ref] for ref in pair["tied_refs"]], unit)
                    current = f"同刻记录 {values}，先后不明"
                elif field == "aligned" and weekly and len(set(row["sessions"])) != pair["sizes"][1]:
                    title = f"上周同期中位数（纳入 {pair['sizes'][0]} 场）"
                    count = f"本周实记 {len(set(row['sessions']))} 场，纳入中位数 {pair['sizes'][1]} 场"
                    current = count if pair["after"] is None else f"{current}（{count}）"
                prior = show(pair["before"], unit)
                if field == "last" and pair.get("reason"):
                    if pair.get("record_change"):
                        diff = cell(pair["record_change"]) + "，不判同条件变化"
                    diff += " · " + cell(pair["reason"])
                    if pair.get("previous_load"):
                        prior = cell(pair["previous_load"]) + " × " + show(pair["display_before"], unit)
                        current = cell(row["load"]) + " × " + current
                    elif len(pair["refs"]) == 1:
                        prior = "暂无上次记录" if not pair.get("evidence_refs") else "上次无法唯一对应"
                lines.append(
                    f"|{name}|{cell(row['load'])}|{title}|{prior}|{current}|{diff}|"
                )
        lines.append("")
        if detail := scope.get("followup_focus"):
            for source in detail["sources"]:
                lines.append(f"- 关注来源 · 截至 {source['cutoff_time']} · 原签发 {source['source_id']}")
            lines.append("")
        for table in scope.get("tables", ()):
            lines.append("#### " + cell(table["name"]) + " · 逐场记录")
            if table["note"]:
                lines.append(cell(table["note"]) + cell(table.get("changes", "")))
            days = Counter(entry["date"] for entry in table["rows"])
            for entry in table["rows"]:
                values = "、".join(
                    f"第 {slot} 组 {cell(load)} × {show(n, cell(marks[ref]['unit']))}（自报 {cell(reserve)}）"
                    for slot, load, n, reserve, ref in zip(entry["positions"], entry["loads"], entry["values"],
                                                          entry["rir"], entry["refs"], strict=True))
                total = f"合计 {entry['total']:g} 次" if entry["total"] is not None else "不合计"
                date = entry["date"]
                if days[date] > 1:
                    date += " " + marks[entry["refs"][0]]["local_time"]
                devices = dict.fromkeys(
                    marks[ref]["device_label"] for ref in entry["refs"] if marks[ref].get("device_label")
                )
                if devices:
                    date += " · " + "、".join(devices)
                lines.append((f"- {date} · {values} · {total} " + cell(entry["reason"])).rstrip())
            lines.append("")
        for item in scope.get("attempts", []):
            lines.append(
                "- "
                + cell(item["note"])
                + " · 原组 "
                + "、".join(f"{ref} 修订 {marks[ref]['revision']}" for ref in item["refs"])
            )
        for row in scope["rows"]:
            if row.get("context"):
                lines.append("- " + cell(row["label"]) + " · " + cell(row["context"]))
            for ref in dict.fromkeys([*row["last"]["refs"], *row["aligned"]["refs"], *row["refs"]]):
                p = marks[ref]
                sleep = graph["sleep"].get(p.get("night"))
                paired = f" · 练前主睡眠 {sleep['minutes']:g} 分钟" if sleep else ""
                reason = row["breaks"].get(ref)
                missing = "、".join(p.get("missing", ()))
                method = p["rest_recorded_method"]
                rest = show(p["rest_seconds"], "秒")
                lines.append(
                    f"- {p['date']} {p['local_time']} · {cell(p['exercise'])}第 {p['set_position']} 组"
                    f" · {cell(p['load'])} × {show(p['value'], cell(p['unit']))} · 自报 "
                    + ("" if p.get("rpe") is not None else "RIR ")
                    + f"{p.get('rir_label', '未填')} · 实际休息 {rest}"
                    + (f"（{cell(method)}）" if method else "")
                    + paired
                    + (" · 组开始时刻未记录" if not p.get("set_started_at") else " · 开始 " + cell(p["set_started_at"]))
                    + (" · 约定休息 " + cell(p["rest_protocol"]) if p.get("rest_protocol") else "")
                    + (
                        f" · 计划休息 {p['rest_planned']:g} 秒"
                        if p.get("rest_planned") is not None
                        else ""
                    )
                    + (
                        f" · 依时刻推算间隔 {p['rest_inferred']:g} 秒"
                        if p.get("rest_inferred") is not None
                        else ""
                    )
                    + (f" · {cell(p['status'])}" if p.get("status") else "")
                    + (f" · {reason}" if reason and reason != p.get("status") else "")
                    + (f" · 待确认{missing}" if missing else "")
                    + f" · 原组 {ref} · 修订 {p['revision']}"
                )
        lines.append("")
    return lines
