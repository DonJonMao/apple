"""Describe shared body observations across distinct, already scoped tasks.

This joins existing descriptive pairs by their original body records. It does
not estimate whole-body recovery, count muscle attributions as independent
observations, or introduce a prescription or a statistical decision threshold.
"""
import json
from collections import defaultdict

from healthzip.science.contracts import canonical_hash
from healthzip.training.ontology import muscle_target_registry

VERSION = "cross-target-body-observations-1"
LIMITATIONS = [
    "不同部位关联的同一身体记录仍是同一次观察，不增加独立身体样本。",
    "共同变化不能确定原因，也不证明全身或局部恢复异常；各动作及相反观察仍需分别核对。",
]


def _body_references(refs):
    return (isinstance(refs, (list, tuple)) and len(refs) == 2
            and all(isinstance(group, (list, tuple)) and group
                    and all(isinstance(ref, str) and ref.strip() for ref in group) for group in refs))


def _known_protocol(identity, *, require_device=False):
    if not isinstance(identity, (list, tuple)) or len(identity) != 4:
        return False
    source, device, protocol, _ = identity
    # Cross-task claims and late-arrival review require an identified device.
    # Keep the established same-task, same-stream protocol rule separate.
    if require_device and (not isinstance(device, str) or device.strip().casefold() in {"", "unknown", "unspecified"}):
        return False
    # Source stream identities preserve missing protocol IDs. Matching two
    # unknown values is not evidence that the measurement protocol was equal.
    if not isinstance(source, str) or not source.strip() or source.startswith("unknown_source:"):
        return False
    if isinstance(protocol, str) and protocol.startswith("["):
        try:
            decorated = json.loads(protocol)
            protocol = decorated[0] if isinstance(decorated, list) and len(decorated) == 2 else None
        except (ValueError, TypeError):
            return False
    base = protocol.partition(";")[0].strip() if isinstance(protocol, str) else ""
    return bool(base) and base.casefold() != "unknown" and not base.startswith("context:")


def _muscle_family(target, registry):
    visited = set()
    while target in registry and target not in visited:
        visited.add(target)
        row = registry[target]
        if row["kind"] == "muscle":
            return target
        target = row.get("parent_id")
    return None


def cross_target_review(cases):
    registry = {row["target_id"]: row for row in muscle_target_registry()["entities"]}
    groups = {}
    for case in cases:
        for fact in case.get("descriptive_facts") or ():
            latest = next((point["id"] for point in reversed(fact.get("points") or ())
                           if point.get("phase") == "in_period"), None)
            if not fact.get("week", {}).get("latest_variant", True):
                continue
            body = fact.get("week", {}).get("body") or fact.get("body") or {}
            observations = [("main_sleep_minutes", body.get("sleep") or {})]
            observations.extend((item["metric"], item) for item in body.get("physiology") or ()
                                if item["metric"] == "resting_heart_rate_bpm")
            for metric, observation in observations:
                for role in ("support", "counterexamples"):
                    for pair in observation.get(role) or ():
                        # Earlier cochange stays in each task's complete body
                        # evidence. A later rebound must not leave the overall
                        # next-step priority anchored to an old falling pair.
                        if role == "support" and pair["to_ref"] != latest:
                            continue
                        if (not _known_protocol(pair.get("source_protocol"), require_device=True)
                                or not _body_references(pair.get("body_refs"))):
                            continue
                        identity = {key: pair[key] for key in (
                            "from_date", "to_date", "source_protocol", "body_refs", "body_before", "body_after")}
                        identity["body_revisions"] = pair.get("body_revisions")
                        identity["metric"] = metric
                        group = groups.setdefault(canonical_hash(identity), {**identity, "supports": {}, "counterexamples": {}})
                        task = {"target_id": case["target_id"], "target_label": case["target_label"],
                                **{key: fact[key] for key in ("exercise_id", "exercise", "series_id")},
                                **{key: pair[key] for key in (
                                    "from_ref", "to_ref", "outcome_before", "outcome_after", "outcome_unit")}}
                        key = (case["target_id"], fact["series_id"], pair["from_ref"], pair["to_ref"])
                        group["supports" if role == "support" else "counterexamples"][key] = task

    pairs, readings = [], []
    for _, group in sorted(groups.items(), key=lambda item: (item[1]["to_date"], item[1]["from_date"], item[0])):
        by_target = defaultdict(set)
        for task in group["supports"].values():
            by_target[task["target_id"]].add(task["exercise_id"])
        # A compound exercise appearing under several muscle attributions is
        # still one task. Each participating scope needs a distinguishable
        # task, rather than an identical/subset copy of another scope's facts.
        participating = {target for target, exercises in by_target.items()
                         if _muscle_family(target, registry) and any(
                                _muscle_family(other_target, registry)
                                and _muscle_family(target, registry) != _muscle_family(other_target, registry)
                                and exercises - other and other - exercises
                                for other_target, other in by_target.items() if other_target != target)}
        if len(participating) < 2:
            continue
        supports = [task for task in group["supports"].values() if task["target_id"] in participating]
        counterexamples = list(group["counterexamples"].values())
        for tasks in (supports, counterexamples):
            tasks.sort(key=lambda task: (task["target_id"], task["exercise_id"], task["series_id"]))
        pairs.append({**group, "supports": supports, "counterexamples": counterexamples})
        labels = "、".join(dict.fromkeys(task["target_label"] for task in supports))
        measure = "主睡眠时长" if group["metric"] == "main_sleep_minutes" else "静息心率"
        unit = "分钟" if group["metric"] == "main_sleep_minutes" else "bpm"
        readings.append(
            f"{group['from_date']} 至 {group['to_date']}，{labels}相关的不同动作记录同时减少，"
            f"并与同来源同协议{measure} {group['body_before']:g}→{group['body_after']:g} {unit}共同出现；"
            "优先扩大核对训练当天感受、热身及整体安排，同时分别保留各动作的观察。")
        if counterexamples:
            contrary = "、".join(dict.fromkeys(task["exercise"] for task in counterexamples))
            readings.append(f"同一身体配对中，{contrary}还有相反观察，限制了用该指标统一解释各部位变化。")
    if pairs:
        readings.extend(LIMITATIONS)
    return {"version": VERSION,
            "status": ("mixed_observations" if any(pair["counterexamples"] for pair in pairs)
                       else "cochange_observed" if pairs else "not_established"),
            "priority": "day_state_and_overall_arrangement" if pairs else "individual_task_review",
            "target_ids": sorted({task["target_id"] for pair in pairs for task in pair["supports"]}),
            "exercise_ids": sorted({task["exercise_id"] for pair in pairs for task in pair["supports"]}),
            "pairs": pairs, "reading": readings, "limitations": list(LIMITATIONS)}
