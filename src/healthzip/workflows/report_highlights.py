"""First-screen evidence drawn from the signed runs, never from a live record."""

from collections import defaultdict

from .recorded_progress import execution_for_refs, execution_note


def _dense(scope, facts):
    rows = scope["rows"]
    # A prior question awaiting a retest is distinct from an ineligible
    # baseline, changed conditions or a revision that needs reconciliation.
    if any(not item.get("source") for item in scope["pending"]) or scope["guide"].get(
        "execution_change"
    ):
        return
    tasks = defaultdict(list)
    for r in rows:
        f = facts[r["series_id"]]
        if (
            r["breaks"]
            or r["ambiguous"]
            or r["unconfirmed"]
            or not r["position"]
            or f.get("condition_split")
            or any(p["condition"].get("side") in ("left", "right") for p in f["points"])
            or (
                r.get("followup")
                and r["followup"]["status"]
                not in {"observed_level", "observed_fall", "observed_rise"}
            )
            or f["in_period"]["excluded_transitions"]
            or not f["in_period"]["recent"]
        ):
            return
        tasks[r["exercise_id"], r["name"]].append(r)
    if len({name for _, name in tasks}) != len(tasks):
        return
    # Preserve split conditions and uneven coverage in the detailed headline.
    for group in tasks.values():
        if (
            len({r["position"] for r in group}) != len(group)
            or len({(r["unit"], r["load"], tuple(r["sessions"])) for r in group}) != 1
        ):
            return
    declines = [r for r in rows if r["direction"] == "fall"]
    repeated = [r for r in declines if facts[r["series_id"]]["in_period"]["trailing_decreases"] > 1]
    if len(repeated) != 1:
        return
    primary = repeated[0]
    # A qualified reading on a different task must keep its own conditions.
    # The primary task still needs the contextual reader for its other slots.
    if any(r["context"] for r in rows if r["exercise_id"] == primary["exercise_id"]):
        return
    steps = facts[primary["series_id"]]["in_period"]["recent"]
    refs = [steps[0]["from_ref"], *(step["to_ref"] for step in steps)]
    if refs != primary["refs"][-len(refs) :]:
        return
    title = (
        f"{primary['name']}第 {primary['position']} 组连续 {len(steps)} 次回落，"
        f"{steps[0]['before']:g}→{steps[-1]['after']:g} {primary['unit']}"
    )
    sequence = [steps[0]["before"], *(step["after"] for step in steps)]
    title += "（最近 " + "→".join(f"{value:g}" for value in sequence) + "）"
    parts = [title]
    companions = []
    key = (primary["exercise_id"], primary["name"])
    for task in [key, *(t for t in tasks if t != key)]:
        group = [r for r in tasks[task] if r is not primary]
        if not group:
            continue
        by_change = defaultdict(list)
        for r in group:
            run = facts[r["series_id"]]["in_period"]
            if r["direction"] == "fall":
                change = "末次下降"
            elif r["direction"] == "rise":
                change = "近期增加"
            elif r["direction"] == "level":
                change = "持平" if run["pattern"] == "recorded_equal" else "末两场持平"
            else:
                return
            by_change[change].append(r["position"])
        notes = []
        for change, slots in by_change.items():
            all_sets = len(slots) == len(tasks[task]) and len(slots) > 1
            subject = "各组" if all_sets else "第 " + "、".join(map(str, sorted(slots))) + " 组"
            if change == "持平" and task == key:
                values = [r["first"] for r in group if r["position"] in slots]
                if len(set(values)) == 1:
                    change += f"（{values[0]:g} {group[0]['unit']}）"
            notes.append(subject + change)
        parts.append(("" if task == key else task[1]) + "，".join(notes))
        companions.append([r["series_id"] for r in group])
    if any(r["direction"] == "rise" and r["exercise_id"] != primary["exercise_id"] for r in rows):
        parts[1] = "动作分化，" + parts[1]
    scope["titles"]["month"] = "。".join(parts)
    scope["highlight"] = dict(
        title=title,
        others="。".join(parts[1:]),
        companions=[
            dict(text=text, series_ids=ids) for text, ids in zip(parts[1:], companions, strict=True)
        ],
        refs=refs,
        load=primary["load"],
        total=len(primary["refs"]),
        series_id=primary["series_id"],
    )


def qualify_highlight(scope, inventory):
    """The connected decline can start after the first recorded visit."""
    peak = scope.get("highlight")
    if not peak:
        return
    item = next(i for i in scope["progress"] if peak["refs"][0] in i["refs"])
    peak["execution"] = execution_for_refs(item, peak["refs"], inventory)
    if note := execution_note(peak):
        peak["title"] += "。" + note.rstrip("。")
    by_series = {row["series_id"]: row for row in scope["rows"]}
    by_task = {p["exercise_id"]: p for p in scope["progress"]}
    for other in peak["companions"]:
        rows = [by_series[sid] for sid in other["series_ids"]]
        task = by_task[rows[0]["exercise_id"]]
        other["refs"] = [u for r in rows for u in r["refs"]]
        if task is item:
            continue
        other["refs"] = task["refs"]
        if (
            task["kind"] == "split"
            or task["execution_changed"]
            or any(row["context"] for row in rows)
        ):
            other["text"] = (task["title"] + "。" + task["short_note"]).rstrip("。")
    peak["others"] = "。".join(c["text"] for c in peak["companions"])
    scope["titles"]["month"] = "。".join(filter(None, [peak["title"], peak["others"]]))


def _order(scope, facts):
    candidates, level = [], []
    for r in scope["rows"]:
        f = facts[r["series_id"]]
        move = f.get("order_transition")
        if (
            not move
            or r["direction"] not in ("fall", "rise", "level")
            or r["ambiguous"]
            or r["unconfirmed"]
            or f.get("condition_split")
            or set(r["breaks"].values()) != {"动作换序"}
        ):
            continue
        a, b = move["before"], move["after"]
        if r["breaks"].get(b) != "动作换序" or a not in r["refs"]:
            continue
        points = {p["id"]: p for p in f["points"]}
        before, after = points[a], points[b]
        if not all(p.get("comparison_eligible") for p in (before, after)):
            continue
        if after.get("previous_actual_ref") != a or after.get("previous_uncertain"):
            continue
        unit = r["unit"]
        when = move["date"][5:].replace("-", "/")
        subject = f.get("display_exercise") or r["name"]
        if move["crossed"]:
            other = "、".join(move["crossed"])
            old, new = ("前", "后") if move["old"] < move["new"] else ("后", "前")
            change = f"{subject}原在{other}{old}，{when} 起移到其{new}"
        else:
            change = f"{subject}从第 {move['old']} 项移到第 {move['new']} 项（{when}）"
        if len(r["breaks"]) > 1:
            change = "多次换序，最近一次" + change
        # A turn at the new position may end exactly where the first
        # post-move set started. Retain the entire post-move evidence.
        segment = r["refs"][r["refs"].index(b) :]
        run = f["in_period"]["recent"]
        if not run or [run[0]["from_ref"], *(t["to_ref"] for t in run)] != segment[-len(run) - 1 :]:
            continue
        start, end = run[0]["before"], run[-1]["after"]
        new = f"{start:g}→{end:g} {unit}"
        direction = r["direction"]
        new_refs = set(segment)
        rising_again = direction == "rise" and any(
            t["delta"] < 0 and t["from_ref"] in new_refs for t in f["in_period"]["transitions"]
        )
        if len(run) > 1 and direction != "level":
            verb = "降至" if direction == "fall" else "回升至" if rising_again else "增至"
            new = f"从 {start:g} {unit}连续 {len(run)} 次{verb} {end:g} {unit}"
        check = {
            "level": "核对末次持平后是否有变化",
            "fall": "核对下降是否持续",
            "rise": "看回升能否保持" if rising_again else "看增加能否保持",
        }[direction]
        changes = level if r["direction"] == "level" else candidates
        changes.append(
            dict(
                title=f"{change}。新位置 {new}，原位置 {before['value']:g} {unit}另看",
                series_id=r["series_id"],
                refs=[a, *segment],
                check=check,
                extended=len(segment) > 2,
                subject=subject,
            )
        )
    if not candidates and all(r["direction"] == "level" for r in scope["rows"]):
        candidates = level
    if len(candidates) == 1:
        scope["order"] = candidates[0]
    elif candidates:
        # No single winner. Keep each move and its own set of originals.
        scope["order"] = dict(
            title="。".join(move["title"] for move in candidates),
            series_ids=[move["series_id"] for move in candidates],
            refs=[ref for move in candidates for ref in move["refs"]],
            check="，".join(move["subject"] + "先" + move["check"] for move in candidates),
            extended=any(move["extended"] for move in candidates),
        )


def annotate_month(scope, facts, focus):
    if focus not in {"combined", "sleep", "heart_rate", "overall", "followup"}:
        _order(scope, facts)
        if not scope.get("order"):
            _dense(scope, facts)
