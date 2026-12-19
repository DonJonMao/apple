"""Reconcile the local calendar's completed work with the frozen reading.

Never count graph marks directly. They may include reference sets and stopped
attempts, and one original can legitimately appear in several target views.
"""

from collections import defaultdict
from html import escape
from zoneinfo import ZoneInfo

from healthzip.analytics.training_performance import ENDPOINTS
from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record

from .report_reading import load_basis_text, number, outcome_unit_label


def _unplotted(source, reason):
    row = flatten_record(source)
    facts = [
        f"{number(row[key])} {unit}"
        for key, unit in (("reps", "次"), ("duration_s", "秒"), ("distance_m", "米"))
        if row.get(key) is not None
    ]
    if row.get("load_value") is not None:
        facts.append(
            f"{load_basis_text(row.get('load_basis'))} {row['load_value']} {row.get('load_unit') or '单位未记'}"
        )
    return {
        "id": source["set_uuid"],
        "revision": source.get("revision"),
        "session_id": source["session_id"],
        "instance": source.get("session_exercise_id"),
        "exercise": row.get("exercise_name") or row.get("exercise_id") or "动作未注明",
        "at": source["ended_at"],
        "actual": " · ".join(facts) or "未记可绘制的实绩",
        "reason": reason,
    }


def _check_mark(source, mark, record):
    """Reject stale joins even when all three dictionaries have the same size."""
    for key in ("revision", "session_exercise_id", "session_id"):
        if not source.get(key) == mark.get(key) == record.get(key):
            raise ValueError("原组身份或修订不一致，停止签发")
    raw = flatten_record(source)
    field, unit = ENDPOINTS.get(record["mode"], (None, None))
    if (
        not mark["exercise_id"] == record["exercise_id"] == raw.get("exercise_id")
        or mark["occurred_at"] != source["ended_at"]
        or (unit and (record["unit"] != unit or mark["unit"] != outcome_unit_label(unit)))
        or mark["load_basis"] != record["load_basis"]
        or not mark["load_unit"] == record["load_unit"] == raw.get("load_unit")
        or not mark["load_value"] == record["load"] == finite(raw.get("load_value"))
        or not mark["value"] == record["value"] == finite(raw.get(field))
    ):
        raise ValueError("图表原组与实绩、时间或单位不一致，停止签发")


def _workout_only(summary, days):
    activities = [a for d in days for a in d.get("activities", ())]
    if not activities:
        return
    confirmed = sum(not a.get("count_exclusion_reason") for a in activities)
    pending = len(activities) - confirmed
    suffix = f"，另有 {pending} 条待核对" if pending else ""
    text = f"已导入运动 {confirmed} 场{suffix}。整场记录不含逐组重量、次数或时长。"
    summary["workout_only"] = {
        "reading": text,
        "records": [
            {k: a[k] for k in ("record_id", "source_revision_id", "start_utc")} for a in activities
        ],
    }
    summary["brief"]["finding"] = text + summary["brief"]["finding"]


def _prior_limit(items):
    affected = [item for item in items if item["prior_unknown"]]
    if not affected:
        return ""
    subject = "各动作" if len(affected) == len(items) else "、".join(i["name"] for i in affected)
    return subject + "缺组开始时刻，组前完成量待核。"


def supplements(scope):
    """Only independent observations not already included by the local reader."""
    if note := scope.get("peak_note"):
        yield dict(
            role="finding", kind="peak", text=note, series_ids=[scope["highlight"]["series_id"]]
        )
    for part in scope.get("coverage_parts", ()):
        subject = part["exercise_id"]
        affected = [r for r in scope["rows"] if r["exercise_id"] == subject]
        events = [e for e in scope["restrictions"] if e["exercise_id"] == subject]
        if events:
            table = next(t for t in scope["tables"] if t["exercise_id"] == subject)
            for event in events:
                series = [r["series_id"] for r in affected if event["ref"] in r["refs"]]
                yield dict(
                    role="finding",
                    kind="event",
                    text=event["note"] + "。",
                    series_ids=series,
                    run_refs=[event["ref"]],
                )
            for entry in table["rows"]:
                if not entry["reason"] or entry["restriction_refs"]:
                    continue
                members = entry["break_refs"] or entry["refs"]
                included = [r for r in affected if set(r["refs"]).intersection(members)]
                valid = {u for r in included for u in r["refs"]}
                yield dict(
                    role="finding",
                    kind="coverage",
                    text=table["name"]
                    + "，"
                    + entry["date"][5:].replace("-", "/")
                    + " "
                    + entry["reason"]
                    + "。",
                    series_ids=[r["series_id"] for r in included],
                    run_refs=[u for u in members if u in valid],
                )
            continue
        ids = [r["series_id"] for r in scope["rows"] if r["exercise_id"] == part["exercise_id"]]
        yield dict(
            role="finding",
            kind="coverage",
            text=part["text"],
            series_ids=ids,
            run_refs=part["refs"],
        )
    for part in scope.get("distribution_parts", ()):
        ids = [r["series_id"] for r in scope["rows"] if r["exercise_id"] == part["exercise_id"]]
        yield dict(
            role="finding",
            kind="distribution",
            text=part["text"],
            series_ids=ids,
            run_refs=part["refs"],
        )


def local_findings(scope, *, include_note=True):
    """Only the observations actually described here take precedence."""
    rows = scope["rows"]
    if peak := scope.get("highlight"):
        yield dict(
            role="finding",
            kind="decline",
            text=peak["title"] + "。",
            series_ids=[peak["series_id"]],
            run_refs=peak["refs"],
        )
        for other in peak["companions"]:
            yield dict(
                role="finding",
                kind="companion",
                text=other["text"] + "。",
                series_ids=other["series_ids"],
                run_refs=other["refs"],
            )
        if include_note:
            yield from supplements(scope)
    elif move := scope.get("order"):
        moved = move.get("series_ids") or [move["series_id"]]
        yield dict(
            role="finding",
            kind="order",
            text=move["title"] + "。",
            series_ids=moved,
            run_refs=move["refs"],
        )
        for other in move["companions"]:
            yield dict(
                role="finding",
                kind="companion",
                text=other["text"] + "。",
                series_ids=other["series_ids"],
                run_refs=other["refs"],
            )
    elif scope.get("latest_tied_refs"):
        yield dict(
            role="finding",
            kind="tied",
            text=scope["titles"]["month"] + "。",
            series_ids=[r["series_id"] for r in rows],
        )


def _task_finding(scope, item):
    ids = [r["series_id"] for r in scope["rows"] if r["exercise_id"] == item["exercise_id"]]
    dates = item["rows"]
    span = dates[0]["date"][5:].replace("-", "/")
    if dates[-1]["date"] != dates[0]["date"]:
        span += " 至 " + dates[-1]["date"][5:].replace("-", "/")
    heading = item.get("restriction_note") or f"{span} {item['title']}。"
    text = heading + item["short_note"]
    if item["missing"]:
        text += "、".join(item["missing"]) + "待确认，仅列实绩。"
    return dict(
        role="finding",
        kind="task",
        text=text,
        series_ids=ids,
        run_refs=item["refs"],
        event_refs=[e["ref"] for e in scope["restrictions"] if e["ref"] in item["refs"]]
        if item.get("restriction_note")
        else [],
    )


def summarize_tasks(scopes, brief, claims, actions, focus, records):
    """Select local readings first, then fill in independent completed tasks."""
    from .observation_handoff import handoff
    from .recorded_progress import important_task

    mixed = focus == "divergent" and any(s["target_id"] is None for s in scopes)
    tasks = [(s, item) for s in scopes for item in s.get("progress", ())]
    composed = len(tasks) > 1 and any(important_task(item) for _, item in tasks)
    if not (mixed or composed) or focus == "overall" or any(not s.get("progress") for s in scopes):
        return
    # _scoped_tracks distinguishes partial memberships even for one physical
    # series. A target label disambiguates those subsets in the whole-body view.
    memberships = defaultdict(set)
    for _, item in tasks:
        memberships[item["exercise_id"]].add(frozenset(item["refs"]))
    split = {key for key, subsets in memberships.items() if len(subsets) > 1}
    protected = any(
        a.get("prior_observation") or a.get("plan") or a.get("stopped_refs") for a in actions
    )
    if not composed and (
        protected
        or any(
            i["kind"] not in {"rise", "fall", "steady", "split", "recorded"} or i["missing"]
            for _, i in tasks
        )
    ):
        return
    local = [list(local_findings(s)) for s in scopes]
    if len(scopes) == 1 and (protected and not composed or scopes[0].get("raw_series")):
        return
    # A special reading covers its own tasks, not a different subset of
    # the same exercise credited to another target. A recent run still
    # cites only its actual endpoints, not the whole monthly series.
    represented = set()
    seen = set()
    excerpts = []
    ordinary = []
    for scope, lines in zip(scopes, local, strict=True):
        if not lines:
            continue
        rows = {r["series_id"]: r for r in scope["rows"]}
        for line in lines:
            sources = [rows[sid] for sid in line["series_ids"]]
            refs = line.get("run_refs") or [ref for row in sources for ref in row["refs"]]
            if line["kind"] != "peak":
                represented.update(line["series_ids"])
            key = (line["kind"], tuple(refs))
            if key not in seen:
                seen.add(key)
                if any(row["exercise_id"] in split for row in sources):
                    line["text"] = scope["label"] + "｜" + line["text"]
                excerpts.append(line)
    for scope, item in tasks:
        line = _task_finding(scope, item)
        if set(line["series_ids"]) <= represented:
            continue
        represented.update(line["series_ids"])
        if item["exercise_id"] in split or (len(scopes) > 1 and not mixed):
            line["text"] = scope["label"] + "｜" + line["text"]
        excerpts.append(line)
        ordinary.append((item, line))
    if composed:
        for scope, lines in zip(scopes, local, strict=True):
            if not lines:
                scope["composed"] = True
    unknown = [(i, c) for i, c in ordinary if i["prior_unknown"]]
    if unknown:
        ids = [sid for _, claim in unknown for sid in claim["series_ids"]]
        excerpts.append(
            dict(role="finding", text=_prior_limit([i for i, _ in ordinary]), series_ids=ids)
        )
        if (
            not protected
            and not any(local)
            and all(a.get("plan_status") == "not_selected" for a in actions)
        ):
            # In quick recordings there may be no qualified comparisons.
            # Retain the actual last two visits of the explicitly lower slots,
            # without promoting the observed counts to a trend.
            points = {p["id"]: p for p in records}
            selected = []
            for item, _ in unknown:
                if len(item["rows"]) < 2 or item["kind"] not in {"fall", "split"}:
                    continue
                left, right = item["rows"][-2:]
                previous = {points[u]["set_position"]: u for u in left["refs"]}
                for uid in right["refs"]:
                    old = previous.get(points[uid]["set_position"])
                    if (old and points[uid]["value"] < points[old]["value"]
                            and all(points[uid][k] == points[old][k]
                                    for k in ("load", "load_unit", "load_basis", "unit"))):
                        selected.extend([uid, old])
            subject = "实记回落组" if selected else "相同组位"
            brief["action"] = f"按计划再练时，点“开始本组”记录实际开始，核对{subject}的实休与实绩。"
            claims.append(dict(role="action", text=brief["action"], series_ids=ids if selected else [],
                               check_refs=selected))
            brief["update"] = "这次只列实绩。开始时刻和执行条件可核对后，再比较后续记录。"
    claims[:] = [c for c in claims if c["role"] != "finding"]
    claims.extend(excerpts)
    prior = [dict(a, display_exercise=None) for a in actions if a.get("prior_observation")]
    brief["finding"] = "".join(c["text"] for c in excerpts) + handoff(
        prior, monthly=True, claims=claims
    )
    if not mixed or protected or any(local):
        return
    if not any(
        p.get(k)
        for p in records
        for k in ("sleep", "physiology", "retrospective_sleep", "late_body")
    ):
        brief["body"] = "缺少可配对的练前身体记录，无法解释不同动作的变化。"
    if unknown:
        return
    # Shorten the next check only if it points at the same original task.
    action_ids = {sid for c in claims if c["role"] == "action" for sid in c["series_ids"]}
    for item, excerpt in ordinary:
        if item["kind"] == "fall" and action_ids and action_ids <= set(excerpt["series_ids"]):
            brief["action"] = item["next"]
            claims.append(dict(role="action", text=item["next"], series_ids=excerpt["series_ids"]))
            break


def _highlights(scopes):
    # One example per distinct kind of change. Keep every task in the directory.
    selected = {}
    runs = {
        tuple(s["highlight"]["refs"]): s["highlight"]["title"] for s in scopes if s.get("highlight")
    }
    featured = {ref for refs in runs for ref in refs}
    conditioned = set()
    labels = {
        "restricted": "执行受限",
        "fall": "留意",
        "load": "换重",
        "rise": "增加",
        "split": "组间变化",
        "slots": "分组负荷",
        "steady": "持平",
        "separate": "分段看",
        "recorded": "已记录",
    }
    for scope in scopes:
        for item in scope.get("progress", ()):
            kind = item["kind"]
            if featured.intersection(item["refs"]) and kind != "restricted":
                continue
            if kind in selected and (kind in conditioned or not item["execution_changed"]):
                continue
            title = item["title"]
            if item["execution_changed"]:
                conditioned.add(kind)
            if kind == "load":
                title += "。" + item["latest_load_note"]
                title += "".join(d["text"] for d in item["execution"] if d["state"] != "constant")
            elif kind in {"split", "restricted", "slots"} or item["execution_changed"]:
                title += "。" + item["short_note"]
            selected[kind] = {
                "label": (
                    "末次回升"
                    if item.get("rebound")
                    else "末次增加"
                    if kind == "rise"
                    else labels.get(kind, "实记")
                ),
                "text": title,
                "refs": item["refs"],
            }
    alerts = {
        a["refs"][0]: {"label": "执行受限", "text": a["note"], "refs": a["refs"]}
        for s in scopes
        for a in s.get("attempts", ())
        if a["active"]
    }
    if alerts:
        selected.pop("restricted", None)
    pending = [
        dict(label="上次关注", text=p["label"], refs=p["refs"])
        for s in scopes
        for p in s.get("pending", ())
        if p.get("prominent")
    ]
    declines = [dict(label="留意", text=title, refs=list(refs)) for refs, title in runs.items()]
    return [*alerts.values(), *pending, *declines, *(selected[k] for k in labels if k in selected)]


def bind_inventory(summary, multi, calendar):
    from .monthly_actions import _points, bind_checks, validate_checks

    bind_checks(summary)
    _bind_inventory(summary, multi, calendar)
    if summary.get("period") == "week":
        validate_checks(summary, _points(summary))
    if summary.get("period") == "month":
        from .monthly_facts import freeze_document

        freeze_document(summary, multi, calendar)


def work_counts(records, other, zone):
    """Calendar totals come from the deduplicated events, independent of area membership."""
    exercises = {r.get("exercise_id") or r.get("catalog_id") or r.get("exercise_name") for r in records}
    days = len({instant(r["ended_at"]).astimezone(zone).date() for r in records})
    sessions = len({r["session_id"] for r in records})
    total = len(records)
    return dict(
        training_days=days, exercises=len(exercises), plotted_work_sets=total - other, other_work_sets=other,
        total=f"{days} 天 · {sessions} 场、{len(exercises)} 个动作、{total} 组",
        extent=f"已绘制 {total-other} 组，另有 {other} 组见原组清单" if other else "",
    )


def _bind_inventory(summary, multi, calendar):
    """Compare the as-of calendar index, raw event replay, evidence and graph."""
    window = summary["window"]
    start, end = instant(window["start"]), instant(window["observed_end"])
    days = [
        day
        for day in calendar["days"].values()
        if day["date"] >= window["start"][:10] and instant(day["window"]["start"]) < end
    ]
    ids = set(calendar["periods"][-1]["training"]["work_set_ids"])
    coverage = summary["coverage"]
    if not ids and not coverage["recorded_work_sets"]:
        _workout_only(summary, days)
        return
    current = [
        r
        for r in multi["raw_training_records"]
        if r.get("completion_state") == "completed"
        and r.get("set_type") == "work"
        and not any(r.get(k) for k in ("deleted_at", "session_deleted_at", "conflicted"))
        and start <= instant(r["ended_at"]) < end
    ]
    originals = {r["set_uuid"]: r for r in current}
    if not (ids == originals.keys() and len(ids) == len(current) == coverage["recorded_work_sets"]):
        raise ValueError("当期工作组与日历索引不一致，停止签发")
    records = {p["id"]: p for p in summary["records"] if p["phase"] == "in_period"}
    graph = summary.get("graph") or {}
    scopes = graph.get("scopes", ())
    linked = {ref for s in scopes for row in s["rows"] for ref in row["refs"]}
    if linked != records.keys() or not linked <= ids:
        raise ValueError("图表与当期原组引用不一致，停止签发")
    other = []
    for uid, source in originals.items():
        if uid not in linked:
            other.append(_unplotted(source, "动作实例、组位或实绩未能进入序列，请核对原组"))
        else:
            _check_mark(source, graph["marks"][uid], records[uid])
            if records[uid]["value"] is None:
                other.append(_unplotted(source, "缺少与动作记录方式对应的数值"))
    counts = work_counts(current, len(other), ZoneInfo(window["timezone"]))
    if (len({r["session_id"] for r in current}) != coverage["sessions"]
            or counts["training_days"] != len(window["training"]["work_dates"])):
        raise ValueError("当期工作组与训练场次不一致，停止签发")
    if other:
        summary["unplotted"] = other
    headings, ordinary = [], []
    sessions_by_id = {s["session_id"]: s for d in days for s in d["sessions"]}
    notes = {}
    gaps = defaultdict(list)
    for scope in scopes:
        scope["work_sets"] = len({uid for row in scope["rows"] for uid in row["refs"]})
        if scope["target_id"] is not None:
            headings.append(scope["label"])
        for item in scope.get("progress", ()):
            if scope["target_id"] is None:
                ordinary.append(item["name"])
            if item["missing"]:
                gaps[tuple(item["missing"])].append(item["name"])
            for row in item["rows"]:
                session = sessions_by_id.get(row["session_id"], {})
                if note := session.get("notes"):
                    row["session_note"] = note
                    row["session_revision"] = session["revision"]
                    source = notes.setdefault(
                        row["session_id"],
                        dict(date=row["date"], note=note, refs=[], revision=session["revision"]),
                    )
                    source["refs"].extend(ref for ref in row["refs"] if ref not in source["refs"])
    total, extent = counts["total"], counts["extent"]
    overview = {
        **counts,
        "targets": headings,
        "ordinary": ordinary,
        "highlights": _highlights(scopes),
        "notes": list(notes.values()),
        "prior_limit": _prior_limit([i for s in scopes for i in s.get("progress", ())]),
        "gaps": [
            {"fields": list(fields), "names": list(dict.fromkeys(names))}
            for fields, names in gaps.items()
        ],
    }
    from .monthly_actions import references

    overview["action_refs"] = references(summary["next_checks"])
    summary["overview"] = overview
    if graph:
        graph["overview"] = overview
    if not scopes:
        summary["brief"]["finding"] = total + "。" + extent + "。" + summary["brief"]["finding"]


def inventory_lines(summary):
    overview = summary.get("overview")
    if not overview:
        return []
    lines = [overview["total"]]
    if overview["targets"]:
        lines.append(
            "涉及部位与区域 · " + "、".join(overview["targets"]) + "。跨部位的同一组只计一次。"
        )
    if overview["ordinary"]:
        lines.append("未指定部位 · " + "、".join(overview["ordinary"]))
    if overview["extent"]:
        lines.append(overview["extent"])
        for item in summary["unplotted"]:
            lines.append(
                f"- {item['at']} · {item['exercise']} · {item['actual']} · {item['reason']} · "
                f"原组 {item['id']} 修订 {item['revision']} · 实例 {item['instance']}"
            )
    return lines


def progress_lines(summary):
    scopes = (summary.get("graph") or {}).get("scopes", ())
    for scope in scopes:
        items = scope.get("progress", ())
        if not items:
            continue
        yield f"### {scope['label']} · {scope['sessions']} 场 · {scope['work_sets']} 组"
        previous = scope.get("prior_task")
        for item in ([previous] if previous else []) + list(items):
            if item is previous:
                yield "#### 最近两场（含参考场次）"
            elif previous:
                yield "#### 本期实绩"
            yield ""
            yield f"**{item['title']}** · {item['sessions']} 场 · {item['sets']} 组"
            # Only omit an exact repetition for the task actually quoted.
            # Unrelated actions may independently have the same qualification.
            quoted = item is not previous and (
                (scope.get("composed") and item["task_note"] == item["short_note"])
                or (
                    len(scopes) == len(items) == 1
                    and scope.get("synthesis") == "progress"
                    and scope["notes"].get("month") == item["note"]
                )
            )
            if not quoted:
                yield item["note"]
            yield item["next"]
            yield ""
            for row in item["rows"]:
                yield f"- {row['date']} · {row['text']}"
                if row.get("session_note"):
                    yield f"  - 本场备注（修订 {row['session_revision']}） {escape(row['session_note'])}"
        yield ""
