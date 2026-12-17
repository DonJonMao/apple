"""Read one original work position at a time from the existing signed pair lists."""

from collections import defaultdict

from healthzip.analytics.cross_target_report import _known_protocol
from healthzip.analytics.report_observations import (
    exact_reserve,
    sleep_coverage,
    sleep_direction_reading,
)
from healthzip.science.contracts import instant

RHR = "resting_heart_rate_bpm"


def _points(fact):
    return [p for p in fact["points"] if p["phase"] == "in_period"]


def _nights(points):
    """Use local wake dates consistently with the report-wide coverage."""
    return {s.get("date") or s["episode_id"] for p in points for s in p.get("sleep") or () if s.get("episode_id")}


def _shared_exposure(a, b):
    """The same duration alone is insufficient, even for two exercises on the same day."""
    return (
        _known_protocol(a.get("source_protocol"), require_device=True)
        and all(a.get(key) and a[key] == b.get(key) for key in (
            "source_protocol", "from_date", "to_date", "body_refs", "body_revisions"))
        and all(a["body_refs"]) and all(a["body_revisions"])
        and all(a[key] == b[key] for key in ("body_before", "body_after"))
    )


def _same_trajectory(first, other):
    if (first["exercise_id"] == other["exercise_id"] or first["set_position"] != other["set_position"]
            or first["unit"] != other["unit"]):
        return False
    a, b = first["body"]["sleep"], other["body"]["sleep"]
    if a["missing"] or b["missing"] or len(a["pairs"]) != len(b["pairs"]):
        return False
    return all(_shared_exposure(p, q) and p["outcome_before"] == q["outcome_before"]
               and p["outcome_after"] == q["outcome_after"]
               for p, q in zip(a["pairs"], b["pairs"], strict=True))


def _signals(fact, metric):
    if metric == "sleep":
        return [fact["body"]["sleep"]]
    return [s for s in fact["body"]["physiology"] if s["metric"] == metric]


def _opposite(first, candidates, metric):
    supporting = [p for s in _signals(first, metric) for p in s["support"]
                  if p["to_ref"] == first["in_period"]["latest_ref"]]
    if len(supporting) != 1:
        return None
    for other in candidates:
        if other["exercise_id"] == first["exercise_id"] or other["unit"] != first["unit"]:
            continue
        for signal in _signals(other, metric):
            contrary = signal["counterexamples"]
            if (contrary and contrary[-1]["to_ref"] == other["in_period"]["latest_ref"]
                    and contrary[-1]["outcome_after"] > contrary[-1]["outcome_before"]
                    and _shared_exposure(supporting[0], contrary[-1])):
                return other, supporting[0], contrary[-1]
    return None


def _range(pair):
    return f"{pair['body_before']:g}→{pair['body_after']:g}"


def _outcome(pair):
    return f"{pair['outcome_before']:g}→{pair['outcome_after']:g}"


def _conditions(fact, related):
    """Combine identical changes only if the dates and affected slots are known."""
    sessions = [p["session_id"] for p in _points(fact)]
    grouped = defaultdict(list)
    for other in related:
        if other["exercise_id"] != fact["exercise_id"] or not other["set_position"]:
            continue
        points = _points(other)
        if [p["session_id"] for p in points] != sessions or not other["body"]["sleep"]["pairs"]:
            continue
        for label, unit, values in (
            ("实际休息", "秒", [p.get("rest_seconds") for p in points]),
            ("自报余力", "次", [exact_reserve(p) for p in points]),
        ):
            if None not in values and len(set(values)) > 1:
                grouped[label, unit, tuple(values)].append(other)
    messages, links = [], []
    for (label, unit, values), items in grouped.items():
        positions = "、".join(str(n) for n in sorted({o["set_position"] for o in items}))
        recorded = "→".join(f"{n:g}" for n in values)
        messages.append(f"第 {positions} 组{label}也有变化（{recorded} {unit}）。")
        links.extend(o["series_id"] for o in items)
    return "".join(messages), links


def _pulse(fact):
    """Explain RHR on the same training decreases, without voting across other signals."""
    streams = [s for s in fact["body"]["physiology"] if s["metric"] == RHR]
    points = _points(fact)
    tail = {p["to_ref"] for p in fact["in_period"]["tail"]}
    if not tail:
        return ""
    affected = [p for p in points if p["id"] in tail]
    if any(o["metric"] == RHR for p in affected for o in p.get("late_body", ())):
        return "静息心率有记录在训练后才到达，未用于配对。"
    if not streams:
        return ""
    before = fact["in_period"]["tail"][0]["from_ref"]
    protocols = {tuple(o.get("source_protocol") or ()) for p in points
                 if p["id"] in tail or p["id"] == before
                 for o in p.get("physiology", ()) if o["metric"] == RHR}
    if any(not _known_protocol(protocol) for protocol in protocols):
        return "静息心率协议未确认，保留原值。"
    if len(protocols) > 1:
        return ("静息心率存在来源变化，分开核对。" if len({p[0] for p in protocols}) > 1
                else "静息心率设备或协议不同，分开核对。")
    pairs = [p for s in streams for p in s["pairs"] if p["to_ref"] in tail]
    if not pairs:
        return "近期回落缺少可配对的练前静息心率。"
    rising = sum(p["body_after"] > p["body_before"] for p in pairs)
    if rising == len(tail):
        return f"这 {rising} 次回落也伴随静息心率升高（{pairs[0]['body_before']:g}→{pairs[-1]['body_after']:g} bpm）。"
    if len(pairs) == len(tail) and not rising:
        return "回落时静息心率未升高，与睡眠线索不一致。"
    return f"有 {len(pairs)} 次静息心率对照，其中 {rising} 次升高。"


def _without_pair(fact, variants, original):
    points = [p for f in variants for p in _points(f)]
    sessions = len({p["session_id"] for p in points})
    nights = _nights(points)
    later = [p["retrospective_sleep"] for p in points if p.get("retrospective_sleep")]
    late = {s["date"] for s in later if s["review_eligible"]}
    if late:
        return (f"{sessions} 场中有 {len(late)} 晚主睡眠在训练后补入或确认，仅供回看。"
                "同组位可用的练前睡眠对照为 0 次。")
    if later:
        last = max(later, key=lambda s: instant(s["ended_at"]))
        if last["complete"] is not True:
            timing = {True: "训练前确认的", False: "事后确认的"}.get(last["confirmed_before_training"], "")
            return f"{timing}主睡眠片段记录到 {last['minutes']:g} 分钟，整夜时长未知，不计完整夜。"
        return "主睡眠来源或可见时刻未核实，只列原值。"
    if not nights and any(p.get("unclassified_sleep") for p in points):
        return "有睡眠片段，未确认主睡眠，不能用来核对整夜时长。"
    if not nights:
        if fact["body"]["physiology"]:
            return "缺少睡眠对照。" + (_pulse(fact) or "其他身体记录无法补齐睡眠。")
        return original
    subject = fact.get("display_exercise", fact["exercise"]) if len(variants) == 1 else fact["exercise"]
    intro = f"{subject} {sessions} 场、{len(nights)} 晚主睡眠，严格对照 0 次。"
    if fact.get("prior_work_unknown") and any(not p.get("set_started_at") for p in points):
        return intro + "缺少组开始时刻，组前完成量待核对。"
    if len({(p.get("load"), p.get("load_unit")) for p in points}) > 1:
        return intro + "换重后缺少相邻同重、同组位的重复记录。"
    reasons = {m["reason"] for m in fact["body"]["sleep"]["missing"]}
    if reasons & {"both_missing", "left_missing", "right_missing"}:
        return intro + "相邻场次未能同时取得练前主睡眠。"
    if "source_protocol_changed" in reasons:
        return intro + "睡眠来源或协议不同。"
    if "protocol_unknown" in reasons:
        return intro + "睡眠协议未确认。"
    if "ambiguous" in reasons:
        return intro + "同一时段有多条睡眠记录，不能唯一配对。"
    if "same_day" in reasons or "same_observation" in reasons:
        return intro + "同一天或同一晚的记录不能重复配对。"
    return intro + ("同条件记录不足。" if sessions <= 1 else "请核对组位、顺序和两端记录。")


def _descriptive_span(item, unit):
    """No endpoints across gaps or reversals, even if each observed pair rose."""
    pairs = item["pairs"]
    if len(item["direction_counts"]) != 1:
        return ""
    first, last = pairs[0], pairs[-1]
    contiguous = all(a["to_ref"] == b["from_ref"] for a, b in zip(pairs, pairs[1:]))
    if not contiguous:
        first = last
    suffix = {"repetitions": "次", "s": "秒", "m": "米"}.get(unit, unit or "")
    if first["sleep_outcome_direction"] == "same_level":
        when = "配对记录均为" if contiguous else "最近一对为"
        return f"{when} {last['body_after']:g} 分钟、{last['outcome_after']:g} {suffix}。"
    when = "最近一对" if not contiguous else ""
    if contiguous and first["sleep_outcome_direction"] == "shorter_fall":
        when = f"{len(pairs)} 次回落期间，"
    return (f"{when}睡眠 {first['body_before']:g}→{last['body_after']:g} 分钟，"
            f"实绩 {first['outcome_before']:g}→{last['outcome_after']:g} {suffix}。")


def body_highlight(moving, candidates, focus, original):
    """Read the main task without adding evidence from unrelated dates or variants."""
    if not moving or focus == "order":
        return original, []
    first = moving[0]
    variants = [f for f in candidates if f["exercise_id"] == first["exercise_id"]
                and f["set_position"] == first["set_position"]]
    item = first["body"]["sleep"]
    points = _points(first)
    pairs = item["pairs"]
    if not pairs:
        if pulse := _opposite(first, candidates, RHR):
            other, a, b = pulse
            unit = {"repetitions": "次", "m": "米", "s": "秒"}.get(first["unit"], "")
            return (f"最近同一对练前静息心率记录（{_range(a)} bpm），"
                    f"{first['exercise']}第 {first['set_position']} 组 {_outcome(a)} {unit}，"
                    f"{other['exercise']}第 {other['set_position']} 组却 {_outcome(b)} {unit}，"
                    "不能把回落推广到全身。"), [first["series_id"], other["series_id"]]
        if focus == "heart_rate":
            return original, []
        if not any(p.get("sleep") or p.get("unclassified_sleep") or p.get("retrospective_sleep")
                   for p in points) and not any(p.get("late_body") or p.get("physiology") for p in points):
            return original, []
        if any(s["counterexamples"] for s in first["body"]["physiology"]):
            return "缺少睡眠对照。" + original, []
        # Only combine single visits across loads when none has a repeated
        # measurement. A different load may already have valid pairs.
        if any(f["in_period"]["sessions"] > 1 for f in variants):
            variants = [first]
        return _without_pair(first, variants, original), [f["series_id"] for f in variants]
    n, k = len(item["support"]), len(item["counterexamples"])
    nights = _nights(points)
    slot = f"第 {first['set_position']} 组" if first["set_position"] else ""
    # A shared trajectory is one run of sleep observations. Link both
    # original tasks when the joint counterexample reader describes both.
    matches = [other for other in moving if _same_trajectory(first, other)] if k and not n else []
    names = "、".join(dict.fromkeys(f["exercise"] for f in [first, *matches]))
    title = f"{names}{slot}，{first['in_period']['sessions']} 场、{len(nights)} 晚。"
    count = sleep_direction_reading(item, first["unit"])
    latest = pairs[-1]
    if item["coverage"]["paired_falls"] < item["coverage"]["falls"]:
        detail = sleep_coverage(item)
    elif item["missing"] and latest["to_ref"] != first["in_period"]["latest_ref"]:
        detail = f"另有 {len(item['missing'])} 次未能配对，包括最近一次。"
    elif latest in item["counterexamples"] and latest["body_after"] < latest["body_before"]:
        if latest["outcome_after"] == latest["outcome_before"]:
            detail = f"最近睡眠缩短（{_range(latest)} 分钟），次数仍持平在 {latest['outcome_after']:g} 次。"
        elif all(p in item["counterexamples"] and p["outcome_after"] > p["outcome_before"]
                 for p in pairs) and not item["missing"]:
            detail = (f"睡眠逐次缩短，次数却增加（{pairs[0]['outcome_before']:g}→"
                      f"{latest['outcome_after']:g} 次）。")
        else:
            detail = f"最近睡眠缩短（{_range(latest)} 分钟），次数反而回升（{_outcome(latest)} 次）。"
    elif n and k:
        contrast = next((p for p in reversed(item["counterexamples"]) if p["body_after"] > p["body_before"]), None)
        if contrast:
            detail = f"睡眠回升（{_range(contrast)} 分钟）后，次数仍下降（{_outcome(contrast)} 次）。"
        else:
            detail = ""
    elif k:
        # Retain the dated counterexamples from the original single-signal reader.
        detail = original
    else:
        detail = _descriptive_span(item, first["unit"])
    links = [f["series_id"] for f in [first, *matches]]
    if contrast := _opposite(first, candidates, "sleep"):
        opposite, _, _ = contrast
        other = opposite["body"]["sleep"]
        a, b = item["support"], other["counterexamples"]
        if (not item["missing"] and not other["missing"] and len(a) == len(b) == len(pairs)
                and all(_shared_exposure(p, q) and q["outcome_after"] > q["outcome_before"]
                        for p, q in zip(a, b, strict=True))):
            left = f"{a[0]['outcome_before']:g}→{a[-1]['outcome_after']:g}"
            right = f"{b[0]['outcome_before']:g}→{b[-1]['outcome_after']:g}"
            when = f"同一组睡眠记录逐次缩短（{a[0]['body_before']:g}→{a[-1]['body_after']:g} 分钟）"
        else:
            left, right = _outcome(a[-1]), _outcome(b[-1])
            when = f"最近同一对睡眠记录（{_range(a[-1])} 分钟）"
        detail = (f"{when}，{first['exercise']}第 {first['set_position']} 组 {left} 次，"
                  f"{opposite['exercise']}第 {opposite['set_position']} 组却 {right} 次，不能推广到全身。")
        links.append(opposite["series_id"])
    elif n:
        detail += _pulse(first)
    if (item["missing"] and latest["to_ref"] == first["in_period"]["latest_ref"]
            and item["coverage"]["paired_falls"] == item["coverage"]["falls"]):
        detail += f"另有 {len(item['missing'])} 次相邻记录未能配对。"
    conditions, affected = _conditions(first, candidates)
    limitation = "不能确定原因。" if "不能" not in detail else ""
    return title + count + detail + conditions + limitation, links + affected


def _review_entry(night):
    if night["review_eligible"]:
        label = "训练后补入" if night["known_before_training"] is False else "事后确认"
        reading = f"{label}，仅供回看 · 主睡眠 {night['minutes']:g} 分钟"
    else:
        suffix = "整夜时长未知" if night["complete"] is not True else "来源或时序待核"
        reading = f"主睡眠片段 {night['minutes']:g} 分钟，{suffix}"
    if night["confirmed_at"]:
        timing = "训练前确认" if night["confirmed_before_training"] else "事后确认"
        reading += f" · {timing}于 {night['confirmed_at']}"
    sources = [
        "睡眠 " + night["started_at"] + " 至 " + night["ended_at"],
        "训练开始 " + night["training_started_at"],
        "本次修订可见 " + (night["available_at"] or "未知"),
        " / ".join(str(v or "未注明") for v in night.get("protocol") or ()),
        *night["record_refs"],
        *(r["revision_sha256"] for r in night["revisions"] if r.get("revision_sha256")),
    ]
    if night["confirmation_id"]:
        sources.append("主睡眠确认 " + night["confirmation_id"])
    return {**night, "reading": reading, "sources": sources, "refs": []}


def bind_body_review(graph, ordered, brief, body, evidence, facts, sources):
    """Re-use the original rows and evidence indices; never append graph points or pairs."""
    from .report_reading import number, outcome_unit_label

    entries = {}
    for p in ordered:
        if graph and p["id"] in graph["marks"]:
            notes = []
            for obs in p.get("late_body") or ():
                if obs["metric"] not in {RHR, "hrv_sdnn_ms"} or obs.get("value") is None:
                    continue
                name, unit = ("静息心率", "bpm") if obs["metric"] == RHR else ("SDNN", "ms")
                source = " / ".join(str(v or "未注明") for v in obs["source_protocol"] or ())
                notes.append(f"仅供回看 · {name} {obs['value']:g} {unit} · 观测 {obs['observed_at']} · "
                             f"训练后到达 {obs['available_at']} · {source} · {obs['record_ref']} · "
                             f"修订 {obs['revision'] or '未注明'}")
            if notes:
                graph["marks"][p["id"]]["late_observations"] = notes
        night = p.get("retrospective_sleep")
        if not night or p["phase"] != "in_period":
            continue
        key = p["session_id"], night["episode_id"]
        if key not in entries:
            entries[key] = _review_entry(night)
        item = entries[key]
        item["refs"].append(p["id"])
        if graph and p["id"] in graph["marks"]:
            graph["marks"][p["id"]]["review_night"] = {k: item[k] for k in ("reading", "sources")}
    index = {p["id"]: p for p in ordered}
    later, raw = [], []
    for item in entries.values():
        (later if item["review_eligible"] else raw).append(item)
        by_action = defaultdict(list)
        for ref in item["refs"]:
            p = index[ref]
            by_action[p["session_exercise_id"]].append(p)
        values = []
        for points in by_action.values():
            slots = "、".join(
                f"第 {p['set_position']} 组 " + (
                    f"{number(p['value'])} {outcome_unit_label(p['unit'])}" if p["value"] is not None else "未填"
                ) for p in points
            )
            values.append(f"{points[0]['exercise']} {slots}")
        body.append(f"睡眠结束日 {item['date']} · {item['reading']}。"
                    f"训练开始 {item['training_started_at']}，{'，'.join(values)}。")
    # The scope reader has its own body text for multi-area reports. Do not
    # promote a single missing-pair note over a more specific signed reason.
    if graph:
        for scope in graph["scopes"]:
            marked = [graph["marks"][ref] for r in scope["rows"] for ref in r["refs"]]
            if any(m.get("night") or m.get("review_night") for m in marked):
                scope["guide"]["sleep"] = scope.get("brief", brief)["body"]
    links = defaultdict(list)
    for i, item in enumerate(evidence):
        if item["role"] == "body" and item["metric"] == "main_sleep_minutes":
            links[item["series_id"]].append(i)
    tracks = []
    for sid, fact in facts.items():
        sleep = fact["body"]["sleep"]
        tracks.append({
            "series_id": sources.get(sid, sid), "exercise_id": fact["exercise_id"],
            "position": fact["set_position"], "sessions": fact["in_period"]["sessions"],
            "paired": len(sleep["pairs"]), "support": len(sleep["support"]),
            "direction_counts": sleep["direction_counts"],
            "counterexamples": len(sleep["counterexamples"]), "coverage": sleep["coverage"],
            "missing": sleep["missing"], "evidence": links[sid],
        })
    return {"version": "month-body-review-2", "series": tracks, "retrospective": later,
            "retrospective_nights": len({e["date"] for e in later}), "other_sleep": raw}
