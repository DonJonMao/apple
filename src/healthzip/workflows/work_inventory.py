"""Reconcile the local calendar's completed work with the frozen reading.

Never count graph marks directly. They may include reference sets and stopped
attempts, and one original can legitimately appear in several target views.
"""

from collections import defaultdict
from html import escape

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


def summarize_unassigned(scopes, brief, claims, actions, focus, records):
    """Use one cited observation per exercise for a mixed, unassigned month.

    Keep the existing priority rules for active plans, prior questions,
    conflicting times, training restrictions and shared target judgments.
    """
    if focus != "divergent" or not any(s["target_id"] is None for s in scopes):
        return
    if any(s.get("highlight") or s.get("order") or s.get("latest_tied_refs") for s in scopes):
        return
    tasks = [(s, item) for s in scopes for item in s.get("progress", ())]
    if (
        not tasks
        or len({i["exercise_id"] for _, i in tasks}) != len(tasks)
        or any(not s.get("progress") for s in scopes)
        or any(
            a.get("prior_observation") or a.get("plan") or a.get("stopped_refs") for a in actions
        )
        or any(
            i["kind"] not in {"rise", "fall", "steady", "split", "recorded"} or i["missing"]
            for _, i in tasks
        )
    ):
        return
    excerpts = []
    for scope, item in tasks:
        ids = [r["series_id"] for r in scope["rows"] if r["exercise_id"] == item["exercise_id"]]
        dates = item["rows"]
        span = dates[0]["date"][5:].replace("-", "/")
        if dates[-1]["date"] != dates[0]["date"]:
            span += " 至 " + dates[-1]["date"][5:].replace("-", "/")
        text = f"{span} {item['title']}。"
        if item["kind"] == "split":
            text += item["task_note"]
        excerpts.append(dict(role="finding", text=text, series_ids=ids))
    unknown = [item for _, item in tasks if item["prior_unknown"]]
    if unknown:
        ids = [
            sid
            for (_, item), claim in zip(tasks, excerpts, strict=True)
            if item["prior_unknown"]
            for sid in claim["series_ids"]
        ]
        excerpts.append(
            dict(role="finding", text=_prior_limit([item for _, item in tasks]), series_ids=ids)
        )
        if all(a.get("plan_status") == "not_selected" for a in actions):
            brief["action"] = "按计划再练时，点“开始本组”记录实际开始，核对回落组的实休与次数。"
            claims.append(dict(role="action", text=brief["action"], series_ids=ids))
            brief["update"] = "这次只列实绩。开始时刻和执行条件可核对后，再比较后续记录。"
    brief["finding"] = "".join(c["text"] for c in excerpts)
    claims.extend(excerpts)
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
    for (_, item), excerpt in zip(tasks, excerpts, strict=True):
        if item["kind"] == "fall" and action_ids and action_ids <= set(excerpt["series_ids"]):
            brief["action"] = item["next"]
            claims.append(dict(role="action", text=item["next"], series_ids=excerpt["series_ids"]))
            break


def _highlights(scopes):
    # One example per distinct kind of change. Keep every task in the directory.
    selected = {}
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
            if kind in selected:
                continue
            title = item["title"]
            if kind in {"split", "restricted"}:
                title += "。" + item.get("task_note", item["note"])
            selected[kind] = {
                "label": labels.get(kind, "实记"),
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
    return [*alerts.values(), *pending, *(selected[k] for k in labels if k in selected)]


def bind_inventory(summary, multi, calendar):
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
    exercises = {
        r.get("exercise_id") or r.get("catalog_id") or r.get("exercise_name") for r in current
    }
    dates = window["training"]["work_dates"]
    sessions = {r["session_id"] for r in current}
    if len(sessions) != coverage["sessions"]:
        raise ValueError("当期工作组与训练场次不一致，停止签发")
    counts = dict(
        training_days=len(dates),
        exercises=len(exercises),
        plotted_work_sets=len(ids) - len(other),
        other_work_sets=len(other),
    )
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
    total = f"{len(dates)} 天 · {len(sessions)} 场、{len(exercises)} 个动作、{len(ids)} 组"
    extent = f"已绘制 {len(ids) - len(other)} 组，另有 {len(other)} 组见原组清单" if other else ""
    overview = {
        **counts,
        "total": total,
        "extent": extent,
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
    alerts = [
        ref for s in scopes for a in s.get("attempts", ()) if a["active"] for ref in a["refs"]
    ]
    action_refs = [
        ref
        for i in summary.get("brief_links", {}).get("action", ())
        for ref in summary["evidence"][i]["refs"]
        if ref in graph["marks"]
    ]
    overview["action_refs"] = list(dict.fromkeys(alerts or action_refs))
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
    for scope in (summary.get("graph") or {}).get("scopes", ()):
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
            yield item["note"]
            yield item["next"]
            yield ""
            for row in item["rows"]:
                yield f"- {row['date']} · {row['text']}"
                if row.get("session_note"):
                    yield f"  - 本场备注（修订 {row['session_revision']}） {escape(row['session_note'])}"
        yield ""
