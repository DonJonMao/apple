"""Small signed chart projection. References are scoped to the issuing report."""

from collections import defaultdict
from datetime import datetime, timedelta
from os.path import commonprefix

from healthzip.analytics.report_observations import load_label

from .observation_handoff import _outcome
from .report_reading import outcome_unit_label

VERSION = "working-set-graph-1"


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
    if before["occurred_at"] == after["occurred_at"]:
        return "同刻，先后不明"
    if before.get("exercise_position") != after.get("exercise_position"):
        return "动作换序"
    if before.get("prior_completed_work_sets") != after.get("prior_completed_work_sets"):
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
    groups = defaultdict(list)
    for row in rows:
        if mode == "month":
            change = row["course"]
        else:
            delta = row[mode]["delta"]
            if delta is None:
                change = "暂无同期对照" if mode == "aligned" else "单独记录"
            elif not delta:
                change = "持平"
            else:
                more, less = ("高", "低") if mode == "aligned" else ("多", "少")
                change = (more if delta > 0 else less) + f" {abs(delta):g} " + row["unit"]
        groups[change].append(row)
    parts = []
    for change, items in groups.items():
        name = _label(items, count=mode != "month")
        if len(items) == 1 and any(
            r["name"] == name
            and r["position"] == items[0]["position"]
            and r["load"] != items[0]["load"]
            for r in rows
        ):
            name += "（" + items[0]["load"] + "）"
        if len(rows) > 1 and any(r["name"] == name and r not in items for r in rows):
            name += "第 " + "、".join(str(r["position"]) for r in items) + " 组"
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


def _mark(point):
    row = {
        k: point.get(k)
        for k in (
            "exercise",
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
            "comparison_eligible",
        )
    }
    row.update(
        load=load_label(point.get("load"), point.get("load_unit"), point.get("load_basis")),
        unit=outcome_unit_label(point["unit"]),
        rir=point.get("rir") if not point.get("rir_interval") else None,
    )
    return row


def _row(f, points, week, inventory, sleep, paired):
    segment = f["in_period"]
    summary = _aligned(f, week)
    last = dict(before=None, after=segment["last"], delta=None, refs=[points[-1]["id"]], reason="")
    if week:
        if week["latest_variant"] and (pair := week["pair"]):
            last.update(
                before=pair["before"],
                after=pair["after"],
                delta=pair["delta"],
                refs=[pair["from_ref"], pair["to_ref"]],
            )
        elif week["stopped_ref"] in inventory:
            prev = inventory[week["stopped_ref"]]
            last.update(reason=_restriction(prev, points[-1]), refs=[prev["id"], points[-1]["id"]])
        else:
            last.update(reason="缺少相邻可比记录" if week["latest_variant"] else "此前条件，另看")
    body = week["body"] if week else f["body"]
    pairs = []
    for pair in body["sleep"]["pairs"]:
        refs = [pair["from_ref"], pair["to_ref"]]
        pairs.append(refs)
        for ref, minutes in zip(refs, (pair["body_before"], pair["body_after"]), strict=True):
            (source,) = inventory[ref]["sleep"]
            episode = source.get("episode_id") or "|".join(source["record_refs"])
            sleep[episode] = dict(
                minutes=minutes,
                ended_at=source.get("ended_at"),
                refs=source["record_refs"],
                revisions=source.get("revisions"),
                protocol=source.get("protocol"),
            )
            paired[ref] = episode
    stops = {
        e["to_ref"]: _restriction(inventory[e["from_ref"]], inventory[e["to_ref"]])
        for e in segment["excluded_transitions"]
    }
    for point in points:
        prior = inventory.get(point.get("previous_actual_ref"))
        if prior and prior["phase"] == "in_period" and prior["series_id"] != point["series_id"]:
            stops[point["id"]] = _restriction(prior, point)
    course = _course(segment)
    if stops:
        summary["delta"] = None
        course = "分段看"
        if segment["recent"]:
            first, last_pair = segment["recent"][0], segment["recent"][-1]
            course = f"分段看，最近 {first['before']:g}→{last_pair['after']:g} {outcome_unit_label(f['unit'])}"
    return dict(
        name=f["exercise"],
        label=f["display_exercise"],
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
                f"反而从 {counter['outcome_before']:g} 增至 {counter['outcome_after']:g} {outcome_unit_label(counter['outcome_unit'])}。回落前睡眠没有缩短。"
            )
    return guide


def project(targets, facts, inventory, actions, weekly, focus):
    """One record per visible UUID, one episode per paired sleep. No database lookups."""
    if not targets:
        return None
    marks, sleep, paired, scopes = {}, {}, {}, []
    questions = {(a["target_id"], a["series_id"]): a for a in actions if a.get("prior_observation")}
    for target in targets:
        rows = []
        for sid in target["series_ids"]:
            f = facts[sid]
            points = [p for p in f["points"] if p["phase"] == "in_period"]
            row = _row(f, points, f["week"] if weekly else None, inventory, sleep, paired)
            question = questions.get((target["target_id"], sid))
            previous = (question or {}).get("followup") or {}
            refs = [*row["refs"], *row["last"]["refs"], *row["aligned"]["refs"]]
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
            rows.append(row)
        if not rows:
            continue
        in_period = [marks[ref] for r in rows for ref in r["refs"]]
        dates = sorted({p["date"] for p in in_period})
        modes = ("last", "aligned") if weekly else ("month",)
        pending = []
        for (tid, sid), action in questions.items():
            if tid != target["target_id"]:
                continue
            prior = action["prior_observation"]
            anchor = prior["baseline"]
            if sid in target["series_ids"] and any(
                r.get("followup")
                for r in rows
                if r.get("followup", {}).get("source") == prior.get("source_id")
                and anchor["id"] in r["followup"]["refs"]
            ):
                continue
            if not weekly and action.get("status") == "awaiting_observation":
                continue
            refs = []
            for pt in [
                prior.get("preceding_record") or {},
                anchor,
                *action.get("new_actuals", ()),
                *action.get("historical_additions", ()),
            ]:
                if pt.get("id") in inventory and pt.get("revision") == inventory[pt["id"]].get(
                    "revision"
                ):
                    refs.append(pt["id"])
                    marks.setdefault(pt["id"], _mark(inventory[pt["id"]]))
            pending.append(
                dict(
                    label=f"{action['exercise']}第 {action['set_position']} 组",
                    refs=list(dict.fromkeys(refs)),
                    note=_outcome(action, monthly=not weekly).lstrip("，"),
                )
            )
        scopes.append(
            dict(
                label=target["label"],
                target_id=target["target_id"],
                rows=rows,
                pending=pending,
                tracks=_layout_tracks(rows, marks),
                guide=_guide(rows, facts, actions, target, weekly, focus)
                if len(targets) == 1 and not pending
                else {},
                sessions=len({p["session_id"] for p in in_period}),
                dates=dates,
                titles={m: _headline(rows, m) for m in modes},
            )
        )
    for ref, night in paired.items():
        if ref in marks:
            marks[ref]["night"] = night
    return dict(version=VERSION, scopes=scopes, marks=marks, sleep=sleep) if scopes else None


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
                lines.append(
                    f"|{name}|{cell(row['load'])}|{title}|{show(pair['before'], unit)}|{show(pair['after'], unit)}|{diff}|"
                )
        lines.append("")
        for row in scope["rows"]:
            for ref in dict.fromkeys([*row["aligned"]["refs"], *row["refs"]]):
                p = marks[ref]
                sleep = graph["sleep"].get(p.get("night"))
                paired = f" · 练前主睡眠 {sleep['minutes']:g} 分钟" if sleep else ""
                reason = row["breaks"].get(ref)
                method = p["rest_recorded_method"]
                rest = show(p["rest_seconds"], "秒")
                lines.append(
                    f"- {p['date']} {p['local_time']} · {cell(p['exercise'])}第 {p['set_position']} 组"
                    f" · {show(p['value'], cell(p['unit']))} · 实际休息 {rest}"
                    + (f"（{cell(method)}）" if method else "")
                    + paired
                    + (f" · {reason}" if reason else "")
                    + f" · 原组 {ref} · 修订 {p['revision']}"
                )
        lines.append("")
    return lines


def annotate_stopped_sets(summary, raw):
    """A recorded zero is neither a completed exposure nor a missing observation."""
    from healthzip.science.contracts import instant

    window = summary["window"]
    first, end = map(instant, (window["start"], window["observed_end"]))
    attempts = [
        {key: row[key] for key in ("set_uuid", "revision", "exercise_name", "ended_at")}
        for row in raw
        if row.get("set_type") == "work"
        and row.get("completion_state") == "aborted"
        and row.get("reps") == 0
        and not any(row.get(k) for k in ("deleted_at", "session_deleted_at", "conflicted"))
        and row.get("ended_at")
        and first <= instant(row["ended_at"]) < end
    ]
    if attempts:
        summary["stopped_sets"] = attempts
        names = "、".join(dict.fromkeys(p["exercise_name"] for p in attempts))
        summary["brief"]["finding"] += (
            f"{names}另有 {len(attempts)} 组实填 0 次后中止，不计入完成组或趋势。"
        )
