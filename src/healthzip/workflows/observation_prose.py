"""Project frozen task segments and their paired observations into the monthly reading."""
from collections import defaultdict

from healthzip.analytics.report_observations import (
    change_reading,
    has_joint_decline,
    load_label,
    sleep_coverage,
)
from healthzip.analytics.work_set_reading import known_changes, missing_labels
from healthzip.science.contracts import instant

from .observation_execution import next_check
from .observation_handoff import handoff


def current_points(fact):
    return [p for p in fact["points"] if p["phase"] == "in_period"]


def _name(fact):
    return fact.get("display_exercise") or fact["exercise"]


def _names(facts):
    return "、".join(dict.fromkeys(_name(f) for f in facts))


def _execution_check(falling):
    # Keep the group number visible once. A repeated change in one group
    # should not suggest that every set of this exercise changed as often.
    slots = [f["set_position"] for f in falling]
    if (len(falling) > 1 and all(slots) and len(set(slots)) == len(slots)
            and len({f["exercise_id"] for f in falling}) == 1
            and all(not f.get("condition_split") and not f.get("unconfirmed")
                    and not f["in_period"]["excluded_transitions"] for f in falling)):
        repeated = [f for f in falling if f["in_period"]["trailing_decreases"] > 1]
        if len(repeated) == 1:
            first = repeated[0]
            others = "、".join(str(i) for i in sorted(slots) if i != first["set_position"])
            return (f"先核对{_name(first)}的动作执行和实际休息。"
                    f"第 {others} 组分别记录，不必追平高点。")
    return f"先核对{_names(falling)}的动作执行和实际休息" + preceding_work(falling) + "。"


def preceding_work(facts):
    """A count of completed sets is neither prescribed nor measured rest."""
    for f in facts:
        last = current_points(f)[-1]
        count = last.get("prior_completed_work_sets")
        if count:
            return f"。上次做到{_name(f)}前，已完成 {count} 个工作组"
        if count is None and (last.get("exercise_position") or f["set_position"] != 1):
            return f"。上次做到{_name(f)}前已完成多少组还不清楚"
    return ""


def crossed_names(exercise, earlier, later, a, b):
    """Only name neighbours with a unique recorded position at both endpoints."""
    return [name for name, positions in later.items()
            if name != exercise and len(positions) == 1
            and len(earlier.get(name, ())) == 1
            and None not in positions and None not in earlier[name]
            and ((a < b and min(positions) < b and min(earlier[name]) > a)
                 or (a > b and min(positions) > b and min(earlier[name]) < a))]


def _order_change(fact, sessions):
    points = current_points(fact)
    for before, after in reversed(list(zip(points, points[1:]))):
        a, b = before["exercise_position"], after["exercise_position"]
        if a is None or b is None or a == b:
            continue
        if any("ambiguous_time" in p.get("limitations", ()) for p in (before, after)):
            return ""
        earlier = sessions[before["session_id"]]
        later = sessions[after["session_id"]]
        crossed = crossed_names(fact["exercise"], earlier, later, a, b)
        fact["order_transition"] = dict(before=before["id"], after=after["id"],
                                        date=after["date"], old=a + 1, new=b + 1, crossed=crossed)
        if crossed:
            direction = "之后" if a < b else "之前"
            return f"{_name(fact)}移到{'、'.join(crossed)}{direction}"
        return f"{_name(fact)}从第 {a + 1} 项移至第 {b + 1} 项"
    return ""


def label_tracks(facts):
    """Separate equipment/loads by their recorded conditions and dates of use."""
    tasks, sessions = defaultdict(list), defaultdict(lambda: defaultdict(set))
    for fact in facts:
        for point in current_points(fact):
            sessions[point["session_id"]][point["exercise"]].add(point["exercise_position"])
        tasks[fact["exercise_id"]].append(fact)
    for variants in tasks.values():
        variants.sort(key=lambda f: instant(current_points(f)[0]["occurred_at"]))
        equipment = list(dict.fromkeys(f["points"][0]["condition"].get("equipment_instance_id") for f in variants))
        known_equipment = [e for e in equipment if e not in (None, "", "unknown")]
        loads = {(f["load"], f["load_unit"], f["load_basis"]) for f in variants}
        positions = {f["set_position"] for f in variants}
        by_slot = defaultdict(list)
        for f in variants:
            by_slot[f["set_position"]].extend(current_points(f))
        for i, fact in enumerate(variants):
            points = sorted(by_slot[fact["set_position"]], key=lambda p: instant(p["occurred_at"]))
            changes = list(dict.fromkeys(v for a, b in zip(points, points[1:]) for v in known_changes(a, b)))
            fact["recorded_changes"] = changes
            fact["unconfirmed"] = list(dict.fromkeys(
                label for p in current_points(fact) for label in missing_labels(p)
            ))
            qualifiers = []
            if len(equipment) > 1:
                device = fact["points"][0]["condition"].get("equipment_instance_id")
                fact["device_label"] = f"器械 {known_equipment.index(device) + 1}" if device in known_equipment else "器械待核对"
                qualifiers.append(fact["device_label"])
            if len(loads) > 1:
                qualifiers.append(load_label(fact["load"], fact["load_unit"], fact["load_basis"]))
            if len(positions) > 1:
                qualifiers.append(f"第 {fact['set_position']} 组")
            if not fact["unconfirmed"] and all(not missing_labels(v["points"][0]) for v in variants) and len(variants) > len(equipment) * len(positions) * len(loads):
                qualifiers.append(f"条件 {i + 1}")
            fact["display_exercise"] = fact["exercise"] + ("（" + "，".join(qualifiers) + "）" if qualifiers else "")
            fact["condition_split"] = len(variants) > len(positions) and (
                bool(changes) or all(not missing_labels(p) for p in points))
            fact["order_note"] = _order_change(fact, sessions) if fact["order_changed"] else ""


def _direction(f):
    return f["in_period"]["recent_direction"]


def _same_task_reading(facts):
    """One account of identical qualified histories. Keep each slot in the claim."""
    if (len(facts) < 2 or len({f["exercise_id"] for f in facts}) != 1
            or len({f["set_position"] for f in facts}) != len(facts)
            or any(not f["set_position"] or f["unit"] != "repetitions"
                   or f.get("order_changed") or _comparable_motion(f) is None for f in facts)):
        return ""

    def visits(fact):
        return [(p["session_id"], p["session_exercise_id"], p["load"], p["load_unit"],
                 p["load_basis"], p["condition"], p["value"]) for p in current_points(fact)]

    first = facts[0]
    history = visits(first)
    if not all(row[1] for row in history) or any(visits(f) != history for f in facts[1:]):
        return ""
    slots = "、".join(map(str, sorted(f["set_position"] for f in facts)))
    load = load_label(first["load"], first["load_unit"], first["load_basis"])
    summary = change_reading(first, short=True)
    if len(first["in_period"]["recent"]) > 1:
        delta = first["in_period"]["recent"][-1]["delta"]
        if delta:
            summary += f"，最近各{'多做' if delta > 0 else '少做'} {abs(delta):g} 次"
    return f"{first['exercise']} {load}，第 {slots} 组，{summary}"


def target_reading(facts, *, claims=None):
    if shared := _same_task_reading(facts):
        if claims is not None:
            claims.append(dict(role="finding", text=shared + "。", series_ids=[f["series_id"] for f in facts]))
        return shared + "。", ""
    groups = defaultdict(list)
    unconfirmed = defaultdict(list)
    for fact in facts:
        if fact.get("unconfirmed"):
            unconfirmed[fact["exercise_id"], fact["set_position"]].append(fact)
            continue
        # Only merge records sharing the same actual sessions, work position
        # and observed trajectory. Staggered tasks retain their own dates.
        s = fact["in_period"]
        signature = (tuple((p["session_id"], p["value"]) for p in current_points(fact)),
                     fact["set_position"], fact["unit"], s["pattern"], _direction(fact), fact["order_note"])
        groups[signature].append(fact)
    rising = [f for f in facts if _direction(f) == "rise"]
    falling = [f for f in facts if _direction(f) == "fall"]
    split = any(f["condition_split"] for f in facts)
    divergent = any(f["exercise_id"] != g["exercise_id"] for f in rising for g in falling)
    order = [f for f in facts if f["order_note"] and _direction(f) in {"rise", "fall"}
             and not f.get("condition_split") and not f.get("unconfirmed")]
    if not order and all(_direction(f) == "level" for f in facts):
        order = [f for f in facts if f["order_note"] and not f.get("condition_split") and not f.get("unconfirmed")]
    parts = []
    def context(text):
        parts.append(text)
        if claims is not None:
            claims.append(dict(role="finding", text=text + "。", series_ids=[]))

    common = _shared_delta(facts)
    if common:
        parts.append(common)
        if claims is not None:
            claims.append(dict(role="finding", text=common + "。", series_ids=[f["series_id"] for f in facts]))
    if order:
        context("先看动作顺序")
    elif divergent:
        context("近期方向不同")
    for (_, position), group in unconfirmed.items():
        from .report_attempts import actual_label

        originals = sorted((p for f in group for p in current_points(f)), key=lambda p: instant(p["occurred_at"]))
        labels = list(dict.fromkeys(label for f in group for label in f["unconfirmed"]))
        loads = [load_label(p["load"], p["load_unit"], p["load_basis"]) for p in originals]
        same = len(set(loads)) == 1
        visits = len({p["session_id"] for p in originals})
        readings = "、".join(
            f"{p['date'][5:].replace('-', '/')} " + ("" if same else loads[i] + " ") + actual_label(p)
            for i, p in enumerate(originals)
        )
        line = (f"{originals[-1]['exercise']}第 {position or '未知'} 组，{visits} 场实记"
                + (" " + loads[0] if same else "") + "，" + readings + "。"
                + "、".join(labels) + "尚未确认，暂不比较同条件表现")
        parts.append(line)
        if claims is not None:
            claims.append({"role": "finding", "text": line + "。", "series_ids": [f["series_id"] for f in group]})
    if split:
        devices = {f["points"][0]["condition"].get("equipment_instance_id") for f in facts if f["condition_split"]}
        known = list(dict.fromkeys(v for f in facts for v in f.get("recorded_changes", ())))
        kind = "器械改变" if len(devices - {None, "", "unknown"}) > 1 else "负荷或执行条件改变"
        if kind == "器械改变":
            known = [label for label in known if label != "器械"]
        context(kind + ("（" + "、".join(known) + "）" if known else "") + "，分开看，不能跨条件判升降")
    for group in groups.values():
        first = group[0]
        subject = first["order_note"] if first in order else _names(group)
        slot = first["set_position"]
        if slot and first not in order and not all(f"第 {slot} 组" in _name(f) for f in group):
            subject += f"第 {slot} 组"
        if first["in_period"]["sessions"] == 1:
            subject += "（仅 1 场）"
        elif first["in_period"]["sessions"] == 2 and first["in_period"]["pattern"] != "recorded_equal":
            subject += "（仅 2 场）"
        line = subject + "，" + change_reading(first, short=True)
        parts.append(line)
        if claims is not None:
            claims.append({"role": "finding", "text": line + "。", "series_ids": [f["series_id"] for f in group]})
    return "。".join(parts) + "。", ("order" if order else "divergent" if divergent else "conditions" if split else "")


def _duration(minutes):
    hours, remain = divmod(minutes, 60)
    return (f"{hours:g} 小时" if hours else "") + (f" {remain:g} 分钟" if remain or not hours else "")


def _exposure_reading(item, metric, fact):
    sleep = metric == "sleep"
    title = "睡眠" if sleep else "静息心率"
    tail = {pair["to_ref"] for pair in fact["in_period"]["tail"]}
    paired = [p for p in item["pairs"] if p["to_ref"] in tail]
    if not paired:
        return None
    supports = [p for p in item["support"] if p["to_ref"] in tail]
    counter = [p for p in item["counterexamples"] if p["outcome_after"] > p["outcome_before"]]
    before, last = paired[0]["body_before"], paired[-1]["body_after"]
    if len(supports) == len(tail):
        values = [before, *(p["body_after"] for p in paired)]
        sequence = "→".join(map(_duration, values)) if sleep else "→".join(f"{v:g}" for v in values) + " bpm"
        change = "缩短" if sleep else "升高"
        text = f"近 {len(paired)} 次回落与练前{title}{change}共同出现（{sequence}），不能认定原因。"
        if counter:
            text += f"此前也有{title}{change}而表现增加的反例。"
        return metric, text
    elif sleep and len(paired) != len(tail):
        return "execution", sleep_coverage(item)
    elif supports or len(paired) != len(tail):
        return "execution", f"近期回落与{title}变化并不完全对应，无法单独解释。"
    elif sleep:
        times = {p["body_after"] for p in paired}
        amount = f"均睡了 {_duration(last)}" if len(times) == 1 else "睡眠没有缩短"
        text = f"{len(paired)} 次回落前{amount}。"
    else:
        text = "回落前静息心率未升高。"
    if counter:
        p = counter[-1]
        when = f"睡眠缩至 {_duration(p['body_after'])}" if sleep else f"静息心率升至 {p['body_after']:g} bpm"
        unit = {"s": "秒", "m": "米", "repetitions": "次"}.get(p.get("outcome_unit"), "")
        text += f"{when}时，记录反而从 {p['outcome_before']:g} 增至 {p['outcome_after']:g} {unit}。"
    return "execution", text + f"仅凭{title}解释不足，不能判断整体恢复。"


def _body_priority(facts):
    signals = {}
    for fact in facts:
        body = fact["body"]
        observations = [("sleep", body["sleep"])]
        observations.extend(("heart_rate", item) for item in body["physiology"]
                            if item["metric"] == "resting_heart_rate_bpm")
        for metric, item in observations:
            if claim := _exposure_reading(item, metric, fact):
                signals.setdefault(claim, []).append(fact)
    if signals:
        kinds = {kind for kind, _ in signals}
        if len(signals) == 1:
            (kind, text), matched = next(iter(signals.items()))
            return kind, ("" if len(matched) == len(facts) else _names(matched) + "：") + text
        if kinds == {"sleep", "heart_rate"} and all(
                any(fact in matches for (k, _), matches in signals.items() if k == kind)
                for fact in facts for kind in kinds) and all(has_joint_decline(f["body"]) for f in facts):
            return "combined", "回落时同时出现睡眠缩短和练前静息心率升高，不能据此确定原因或诊断恢复异常。"
        if len(kinds) > 1:
            return "execution", "分开核对睡眠、心率和动作执行，不据此判断恢复。"
        if kinds == {"execution"}:
            return "execution", "回落与练前身体变化没有稳定对应。先核对执行差异，不能据此排除恢复问题。"
        return next(iter(kinds)), "各动作的身体记录变化幅度不同，须分别复核，不能判断整体恢复。"
    points = [p for f in facts for p in current_points(f)]
    if any(p.get("late_body") for p in points):
        return "missing", "有训练后才到达的身体记录，不能用来判断当时的状态。"
    if any(p.get("sleep") or p.get("physiology") for p in points):
        if not any(f["body"]["sleep"]["pairs"] or any(
                item["pairs"] for item in f["body"]["physiology"]) for f in facts):
            return "missing", "有身体记录，尚未形成同条件的相邻对照。"
        return "execution", "练前身体记录只作背景，不能据此判断恢复或解释全部变化。"
    return "missing", "没有可用的练前身体配对，仍能核对动作实绩。"


def _joint_reading(overall):
    pair = overall["pairs"][-1]
    supports = "、".join(dict.fromkeys(p["exercise"] for p in pair["supports"]))
    finding = f"{pair['from_date'][-2:]} 至 {pair['to_date'][-2:]} 日，{supports}都回落"
    for counter in pair["counterexamples"]:
        verb = "增加" if counter["outcome_after"] > counter["outcome_before"] else "未减少"
        finding += f"，{counter['exercise']}却{verb}（{counter['outcome_before']:g}→{counter['outcome_after']:g}）"
    sleep = pair["metric"] == "main_sleep_minutes"
    measure = "主睡眠" if sleep else "练前静息心率"
    unit = "分钟" if sleep else "bpm"
    body = f"共用一对{measure}记录（{pair['body_before']:g}→{pair['body_after']:g} {unit}），不能据此判断全身恢复异常。"
    return finding + "。", body


def _higher_median(fact):
    current, reference = fact["in_period"], fact["reference"]
    return bool(current["records"] > 1 and all(
        group["median"] is not None and not group["excluded_transitions"] and group["last_eligible_ref"]
        for group in (current, reference)) and current["median"] > reference["median"])


def brief_reading(targets, actions, overall, facts, training, *, claims=None):
    """Choose the question to test from scope, execution and matching pairs."""
    safety = "仅在计划有安排、状态如常且热身正常时观察。有不适就停，明显疲劳或热身异常按原规则调整。"
    followups = [a for a in actions if a.get("prior_observation")]
    action_subjects = None
    def section(target, selected):
        if claims is None:
            return target["label"] + "相关动作 · " + target_reading(selected)[0]
        prefix = (target["headline"] + "。" if target is targets[0]
                  else target["label"] + "相关动作 · ")
        claims.append(dict(role="finding", text=prefix, series_ids=[]))
        if len(target["series_ids"]) == len(selected):
            claims.extend(target["_parts"])
            return prefix + target["conclusion"]
        return prefix + target_reading(selected, claims=claims)[0]

    if not targets and not followups:
        empty = not training.get("completed_work_sets")
        return "start", {
            "finding": "本月没有已完成的力量工作组记录。" if empty else "已有训练记录，尚无可归到具体部位的工作组。",
            "body": "跑步等运动另列在运动记录里。缺少工作组记录，无法判断力量表现。" if empty else "保留各项实际记录，身体数据不能补足部位归属。",
            "action": "下次做力量训练时，记录器械、负荷和实际完成量。" if empty else "先核对动作与训练部位的对应关系。",
            "update": "同一动作在相同条件下至少两次有实记，才能核对变化。", "safety": ""}
    if not targets:
        finding = "本月没有可核对的新工作组，不能判断月内走势。" + handoff(followups, monthly=True)
        focus = "followup"
        body = "只更新有新证据的动作，单次表现不能确定恢复情况。"
        action = "下次先核对器械、负荷、顺序和实际休息，再看同条件记录能否保持。"
        update = "条件改变的实绩另记，未安排的动作不加练。"
        restricted = [a for a in followups if a["status"] in {"baseline_ineligible", "baseline_not_in_current_evidence"}]
        declining = [a for a in followups if a["status"] == "observed_fall"]
        if restricted:
            action = f"先核对{_names(restricted)}的原组和执行质量。保留本次实绩，等同条件记录再比较。"
        elif declining:
            action = f"下次先核对{_names(declining)}的实际休息、执行顺序和练前状态。"
            update = "原条件下回升会削弱继续下降的判断。各项分开复核。"
    elif overall["pairs"]:
        joint, body = _joint_reading(overall)
        finding = "".join(section(t, [facts[s] for s in t["series_ids"]]) for t in targets) + joint
        if claims is not None:
            claims.append(dict(role="finding", text=joint, kind="shared",
                               series_ids=[s for t in targets for s in t["series_ids"]]))
        focus = "overall"
        action_subjects = []
        action = "先核对当天感受、热身和近期整体安排，再分别看同条件表现。"
        update = "若只有一项回升，就分开复核，减少对共同原因的依赖。"
    else:
        main = targets[0]
        relevant = [facts[sid] for sid in main["series_ids"]]
        finding = section(main, relevant)
        seen = set(main["series_ids"])
        for other in targets[1:]:
            extra = [facts[sid] for sid in other["series_ids"] if sid not in seen]
            if extra:
                finding += section(other, extra)
                seen.update(other["series_ids"])
        falling = [f for f in relevant if _direction(f) == "fall"]
        moving = falling or [f for f in relevant if _direction(f) == "rise"] or relevant
        focus, body = _body_priority(moving)
        focus = main["priority"] or focus
        split = [f for f in falling if any(other["exercise_id"] == f["exercise_id"]
                 and other["set_position"] != f["set_position"] and _direction(other) == "rise" for other in relevant)]
        if split and focus not in {"order", "conditions", "divergent"}:
            focus = "divergent"
            body = "同一动作不同组位有升有降，不能用单次身体记录解释。"
            action_subjects = split
            action = f"先核对{_names(split)}的动作执行和实际休息" + preceding_work(split) + "。"
            update = "同条件回升会削弱继续下降的判断。各组分别更新。"
        elif focus == "order":
            body = "顺序已变，身体记录不能把这两种影响分开。"
            action = "计划允许时按原顺序对照。若沿用新位置，只和新位置比。记录实际顺序和当天感受。"
            update = "恢复原顺序后若回升，值得继续核对，但一次不能确定原因。"
        elif focus == "divergent":
            body = ("同一部位的动作方向不同，不能用身体记录统一解释。" if main.get("target_id")
                    else "不同动作的记录方向不同，不能用身体记录统一解释。")
            action_subjects = falling
            action = _execution_check(falling)
            update = "下次分别核对。回落的动作若回升，会削弱继续下降的判断。"
        elif all(f.get("unconfirmed") for f in relevant):
            needs = list(dict.fromkeys(text for f in relevant for text in f["unconfirmed"]))
            action = "下次先核对" + "、".join(needs[:2]) + "，也可以直接记录本次完成情况。"
            update = "从确认后开始积累可比记录，不追认以往条件。"
        elif focus == "conditions":
            action_subjects = []
            action = "先确认这次使用的器械与负荷，在相同条件下记录实际完成量。"
            update = "只用新条件下的连续记录看变化，旧高点不作为目标。"
        elif focus == "combined":
            action_subjects = []
            action = "先看练前感受和热身，核对近期安排，并分别记录睡眠和静息心率。"
            update = "若两项都接近平常而表现仍低，优先复核执行条件。只变一项时分开看。"
        elif focus == "sleep":
            action = "下次睡眠接近平常时，核对同器械、负荷和顺序下的表现。"
            update = "睡眠接近平常而表现仍低，会削弱单一睡眠解释。同步回升也不证明因果。"
        elif focus == "heart_rate":
            action_subjects = []
            action = "先核对当天感受、热身和近期安排，记录静息心率是否接近平常。"
            update = "若心率接近平常而表现仍低，会削弱单一心率解释。"
        elif not any(f["in_period"]["transitions"] for f in relevant):
            focus = "start"
            action_subjects = []
            action = "先核对器械、负荷、组位和执行质量，再记录同条件下的实际完成量。"
            update = "实记可以逐场查。判断同条件变化，需核对同动作同组位两场的执行情况。"
        else:
            action = ("下次先记下练前疲劳感受，核对同条件表现。" if focus == "missing" else
                      "保持器械、负荷和顺序可比，记下实际休息。")
            if falling:
                subject = _names(falling)
                slots = [f["set_position"] for f in falling]
                if (len(slots) > 1 and all(slots) and len(set(slots)) == len(slots)
                        and len({f["exercise_id"] for f in falling}) == 1
                        and not any(f["condition_split"] or f["unconfirmed"] or f.get("device_label")
                                    for f in falling)):
                    subject = falling[0]["exercise"] + "第 " + "、".join(map(str, sorted(slots))) + " 组"
                action = f"下次看{subject}能否回升并保持，不必追平高点。" + action
                if any(_higher_median(f) for f in falling):
                    action += "不单凭全月中位数更高就加量。"
                update = "原条件下回升会削弱继续下降的判断。持平仅说明未再降，若再降先核对执行条件。"
            elif any(_direction(f) == "rise" for f in relevant):
                action = "下次看同条件下的增加能否保持，记录实际休息与努力程度。"
                update = "能持续保持，再按当前计划核对进阶条件。只有一项回落就分开看。"
            else:
                action_subjects = []
                update = "下次同条件记录若改变，单独更新这一项。"
            if len(falling) > 1:
                update += "只回升一项就分开看。"
        if unconfirmed := [f for f in relevant if f.get("unconfirmed")]:
            # Retain the earlier confirmed segment, but anchor the next check
            # to the latest instance of this task, not the best-known one.
            latest = [f for f in unconfirmed if not any(
                g["exercise_id"] == f["exercise_id"] and g["set_position"] == f["set_position"]
                and instant(current_points(g)[-1]["occurred_at"]) > instant(current_points(f)[-1]["occurred_at"])
                for g in relevant)]
            if latest and len(unconfirmed) < len(relevant) and focus in {"start", "missing", "conditions"}:
                needs = list(dict.fromkeys(text for f in latest for text in f["unconfirmed"]))
                action = "下次先确认" + "、".join(needs[:2]) + "，记录实际完成量。"
                update = "只比较条件已确认的连续记录，不跨过缺项，也不追认旧记录。"
                moving = latest
                action_subjects = latest
    if targets and followups:
        finding += handoff(followups, monthly=True, claims=claims)
        # A later run can answer its own question, even when a missing
        # execution detail keeps the earlier question open.
        if focus in {"missing", "execution", "start"} and len(moving) == 1:
            actual = moving[0]
            prior = next((a for a in followups if a["series_id"] == actual["series_id"]
                          and a["status"] == "observed_under_changed_conditions"
                          and (a.get("followup") or {}).get("history")), None)
            if prior and prior["plan_status"] in {"selected", "not_selected"}:
                action_subjects = [actual]
                action = f"下次轮到{_name(actual)}时，{next_check(prior)}。"
                update = "下一场条件可比时，单独更新这一组。早先的实绩不作目标。"
    if actions and not any(a.get("plan_status") == "selected" for a in actions):
        safety = "状态如常且热身正常时再对照。有不适就停，明显疲劳或热身异常先调整。"
        statuses = {a.get("plan_status") for a in actions}
        if "conditions_changed" in statuses:
            if focus == "order" and all(set(a.get("plan_condition_changes", ())) == {"exercise_position"}
                                        for a in actions):
                action = "计划顺序与末次不同。若恢复原顺序，只和原顺序记录对照。沿用新位置则单独看。"
            else:
                action_subjects = []
                action = "计划条件已改，先核对新条件，再单独记录这次实绩。"
        elif statuses & {"not_scheduled", "group_not_scheduled"}:
            action_subjects = []
            action = "本场未安排对应组，不额外加练，保留待观察。"
        elif focus != "conditions":
            action = "先确认下一次安排，不直接沿用历史负荷。" + action
    body_ids, body_selection = [], {}
    if targets and focus != "overall":
        from .month_body_review import body_highlight

        candidates = [facts[sid] for target in targets for sid in target["series_ids"]]
        body, body_ids = body_highlight(moving, candidates, focus, body, selection=body_selection)
        if (focus == "missing" and not followups and not split and moving[0].get("prior_work_unknown")
                and any(p.get("sleep") and not p.get("set_started_at") for p in current_points(moving[0]))
                and all(a.get("plan_status") in {"selected", "not_selected"} for a in actions)):
            action_subjects = [f for f in relevant if f["exercise_id"] == moving[0]["exercise_id"]]
            action = (f"下次按计划做{moving[0]['exercise']}，每组实际开始时点“开始本组”，"
                      "核对同组位次数和实际休息。")
            update = "此前缺少开始时刻的实绩仍保留，之后只对照条件可核实的相邻训练。"
        elif (focus == "sleep" and not followups and not split
              and all(a.get("plan_status") in {"selected", "not_selected"} for a in actions)):
            action_subjects = [f for f in moving if f["exercise_id"] == moving[0]["exercise_id"]]
            action = (f"下次按计划做{moving[0]['exercise']}，核对同组位的实际休息和次数，"
                      "再看睡眠接近平常时次数是否回升。")
    if claims is not None and targets:
        if focus == "overall":
            ids = [task["series_id"] for task in overall["pairs"][-1]["supports"]]
        else:
            ids = [f["series_id"] for f in moving]
        action_ids = ids if action_subjects is None else [f["series_id"] for f in action_subjects]
        claims.append({"role": "action", "text": action, "series_ids": action_ids})
        claims.append({"role": "body", "text": body, "series_ids": list(dict.fromkeys(body_ids or ids)),
                       **body_selection})
    return focus, {"finding": finding, "body": body, "action": action, "update": update, "safety": safety}


def monthly_direction(f):
    """One recorded trajectory, including the distinction between a turn and a level."""
    s = f["in_period"]
    if f.get("unconfirmed"):
        return "条件待确认"
    if f["condition_split"]:
        return "条件已变"
    if f["order_note"]:
        return "顺序已变"
    if s["excluded_transitions"] or not s["recent"]:
        return "待核对"
    direction = s["recent_direction"]
    if s["pattern"] == "recorded_equal":
        return "持平"
    if direction == "level":
        return "近期持平"
    if s["pattern"] == "fluctuating":
        return "先升后回落" if direction == "fall" else "回升"
    if len(s["transitions"]) == 1:
        return "较上次减少" if direction == "fall" else "较上次增加"
    if len(s["recent"]) == 1:
        return "末次回落" if direction == "fall" else "末次增加"
    return "下降" if direction == "fall" else "提高" if f["unit"] == "repetitions" else "记录值增加"


def _comparable_motion(f):
    # A label can describe coverage, duration or a turning point. Only a
    # connected, eligible final run supplies the direction for a comparison.
    segment = f["in_period"]
    if (f.get("unconfirmed") or f["condition_split"] or f["order_note"]
            or segment["excluded_transitions"] or not segment["recent"]):
        return None
    return _direction(f)


def _exercise_change(variants):
    if len(variants) == 1:
        return monthly_direction(variants[0])
    positions = {f["set_position"] for f in variants}
    if any(f["condition_split"] for f in variants):
        return "条件已变，另有实记待确认" if any(f.get("unconfirmed") for f in variants) else "条件已变"
    if any(f.get("unconfirmed") for f in variants):
        return "条件待确认"
    if any(f["order_note"] for f in variants):
        return "顺序已变"
    directions = {_comparable_motion(f) for f in variants}
    if {"rise", "fall"} <= directions and len(positions) > 1:
        return "组位分化"
    if None in directions:
        return "部分组位待核对" if len(directions) > 1 else "待核对"
    if directions == {"level"}:
        return "持平" if all(f["in_period"]["pattern"] == "recorded_equal" for f in variants) else "近期持平"
    if "level" in directions:
        return "部分组增加，其余近期持平" if "rise" in directions else "部分组回落，其余近期持平"
    if directions == {"fall"}:
        return "近期回落" if any(f["in_period"]["pattern"] == "fluctuating" for f in variants) else "下降"
    if any(f["in_period"]["pattern"] == "fluctuating" for f in variants):
        return "近期增加"
    return "提高" if all(f["unit"] == "repetitions" for f in variants) else "记录值增加"


def shared_change(facts):
    """Describe equal deltas only when the sets share both recent sessions."""
    return _same_task_reading(facts) or _shared_delta(facts)


def _shared_delta(facts):
    if (len(facts) < 2 or len({f["exercise_id"] for f in facts}) != 1
            or len({f["set_position"] for f in facts}) != len(facts)
            or any(not f["set_position"] or f["unit"] != "repetitions"
                   or _comparable_motion(f) not in ("rise", "fall") for f in facts)):
        return ""
    last_pairs = {tuple(p["session_id"] for p in current_points(f)[-2:]) for f in facts}
    deltas = {f["in_period"]["recent"][-1]["delta"] for f in facts}
    if len(last_pairs) != 1 or len(deltas) != 1:
        return ""
    delta = next(iter(deltas))
    count = "两组" if len(facts) == 2 else f"{len(facts)} 组"
    how = "多做" if delta > 0 else "少做"
    result = [f"{facts[0]['exercise']}{count}最近各{how} {abs(delta):g} 次"]
    for f in sorted(facts, key=lambda item: item["set_position"]):
        run = f["in_period"]
        label = f"第 {f['set_position']} 组"
        if run["sessions"] == 2:
            result.append(label + "只记录了 2 场")
        elif len(run["recent"]) > 1:
            result.append(f"{label}已连续 {len(run['recent'])} 次" + ("增加" if delta > 0 else "减少"))
        if delta > 0 and run["last"] < run["max"]:
            result.append(f"{label}回升后仍低于月内最高的 {run['max']:g} 次")
    return "，".join(result)


def monthly_title(facts):
    by_exercise = defaultdict(list)
    for f in facts:
        by_exercise[f["exercise_id"]].append(f)
    counts = defaultdict(int)
    for variants in by_exercise.values():
        counts[_exercise_change(variants)] += 1
    mixed = any(_comparable_motion(f) == "rise" and _comparable_motion(g) == "fall"
                and f["exercise_id"] != g["exercise_id"] for f in facts for g in facts)
    return ("动作分化，" if mixed else "") + "，".join(f"{n} 项{change}" for change, n in counts.items())


def title_groups(targets, facts, *, period):
    """Merge the visible labels only. All member IDs and attributions stay signed."""
    groups = defaultdict(list)
    for t in targets:
        groups[frozenset(t["series_ids"])].append(t)
    for group in groups.values():
        first = group[0]
        label = "、".join(t["label"] for t in group)
        title = (first["conclusion"] if period == "week" else
                 monthly_title([facts[sid] for sid in first["series_ids"]]))
        for t in group:
            t["headline"] = label + "｜" + title
            t["shared_target_ids"] = [item["target_id"] for item in group]
