"""First-screen evidence drawn from the signed runs, never from a live record."""

from collections import defaultdict


def _dense(scope, facts):
    rows = scope["rows"]
    if scope["pending"] or scope["guide"].get("execution_change"):
        return
    tasks = defaultdict(list)
    for r in rows:
        f = facts[r["series_id"]]
        if (
            r["breaks"]
            or r["ambiguous"]
            or r["unconfirmed"]
            or r["context"]
            or not r["position"]
            or f.get("condition_split")
            or any(p["condition"].get("side") in ("left", "right") for p in f["points"])
            or r.get("followup")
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
    steps = facts[primary["series_id"]]["in_period"]["recent"]
    refs = [steps[0]["from_ref"], *(step["to_ref"] for step in steps)]
    if refs != primary["refs"][-len(refs) :]:
        return
    title = (
        f"{primary['name']}第 {primary['position']} 组连续 {len(steps)} 次回落，"
        f"{steps[0]['before']:g}→{steps[-1]['after']:g} {primary['unit']}"
    )
    parts = [title]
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
            if change == "持平" and len(slots) == 1 and task == key:
                row = next(r for r in group if r["position"] == slots[0])
                change += f"（{row['first']:g} {row['unit']}）"
            notes.append(subject + change)
        parts.append(("" if task == key else task[1]) + "，".join(notes))
    scope["titles"]["month"] = "。".join(parts)
    scope["highlight"] = dict(
        title=title,
        others="。".join(parts[1:]),
        refs=refs,
        load=primary["load"],
        total=len(primary["refs"]),
        series_id=primary["series_id"],
    )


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
        latest = r["refs"][-1]
        new = f"{after['value']:g}→{points[latest]['value']:g} {unit}"
        if len(r["refs"]) - r["refs"].index(b) > 2:
            new = f"首次 {after['value']:g}、末次 {points[latest]['value']:g} {unit}"
        changes = level if r["direction"] == "level" else candidates
        changes.append(
            dict(
                title=f"{change}。新位置 {new}，原位置 {before['value']:g} {unit}另看",
                series_id=r["series_id"],
                refs=list(dict.fromkeys([a, b, latest])),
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
        )


def annotate_month(scope, facts, focus):
    if focus not in {"combined", "sleep", "heart_rate", "overall", "followup"}:
        _order(scope, facts)
        if not scope.get("order"):
            _dense(scope, facts)
