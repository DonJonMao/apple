"""Model selection of bounded body explanations, resolved to frozen local facts."""

from collections import defaultdict
from datetime import date
from zoneinfo import ZoneInfo

from healthzip.science.contracts import instant

_ALLOWED = {"sleep_stage", "resting_heart_rate_bpm", "hrv_sdnn_ms", "hrv_rmssd_ms"}
_MEANINGS = {
    "counterexample": "weakens_explanation",
    "mixed": "cooccurrence_with_counterexamples",
    "supports_cooccurrence": "cooccurrence",
    "paired_only": "insufficient_to_explain",
    "retrospective_only": "later_or_same_period_only",
    "insufficient": "unavailable_for_this_target",
}
BODY_PROMPT = (
    "body_relationships 从给定 H 中选择至多两个不同指标，填 "
    "{fact:实际H, interpretation:该H允许的 interpretation}。优先选改变本期解读的配对或反例；"
    "关注独立场次和夜晚的数量。较短睡眠和次数减少同时出现只能描述配对；反例须保留。"
    "回顾观测的记录在训练时尚不可用。缺失不代表指标正常。请勿写机制、诊断或个人原因。"
)


def _rank(row):
    pairs = [pair for pair in row["pairs"] if pair["timing"] == "before_training"]
    outcomes = [pair["outcome"] for pair in pairs]
    variation = abs(outcomes[-1] - outcomes[0]) if outcomes else 0
    return (not (row["supporting"] or row["counterexamples"]), -row["session_count"],
            -row["observation_count"], -variation, row["fact_id"])


def body_packet(case, allow_sensitive):
    # These four established numeric metrics use the same consent gate as the
    # existing case packet. No subjective text, pains, sources or raw IDs enter.
    from .muscle_judgment import _public_names

    exercise_names, _ = _public_names()
    candidates = defaultdict(list)
    for row in case.get("body_relationships", ()):
        if row["metric"] in _ALLOWED and row["status"] in _MEANINGS:
            candidates[row["metric"]].append(row)
    ordered = [row for group in candidates.values() for row in sorted(group, key=_rank)[:2]]
    if not any(row["pairs"] for row in ordered):
        return {}, {}
    scope = case["scope"]
    cutoff = instant(scope["cutoff_time"]).astimezone(ZoneInfo(scope["timezone"])).date()
    local, wire = {}, {}
    for index, row in enumerate(ordered, 1):
        alias = f"H{index}"
        all_pairs = row["pairs"]
        # Preserve earliest and latest coverage without turning an unusually
        # dense report into a second copy of the full trajectory packet.
        pairs = all_pairs if len(all_pairs) <= 8 else [*all_pairs[:4], *all_pairs[-4:]]
        label = exercise_names.get(pairs[0]["exercise_id"]) if pairs else None
        wire[alias] = {
            "metric": row["metric"], "interpretation": _MEANINGS[row["status"]],
            "exercise": label, "session_count": row["session_count"], "observation_count": row["observation_count"],
            "supporting": [item["relation"] for item in row["supporting"]],
            "counterexamples": [item["relation"] for item in row["counterexamples"]],
            "pairs": [{"relative_day": (date.fromisoformat(pair["date"]) - cutoff).days,
                       "value": pair["value"], "unit": pair["unit"], "outcome": pair["outcome"],
                       "outcome_unit": pair["outcome_unit"], "timing": pair["timing"]} for pair in pairs],
        }
        local[alias] = row
    return wire, local


def body_schema(wire):
    choices = [{
        "type": "object", "required": ["fact", "interpretation"], "additionalProperties": False,
        "properties": {"fact": {"type": "string", "enum": [alias]},
                       "interpretation": {"type": "string", "enum": [row["interpretation"]]}},
    } for alias, row in wire.items()]
    return {"type": "array", "items": {"anyOf": choices}, "minItems": 0, "maxItems": 2}


def resolve_body_selection(response_value, local_facts):
    if not isinstance(response_value, list) or len(response_value) > 2:
        raise ValueError("invalid_body_relationship_selection")
    result, metrics = [], set()
    for item in response_value:
        if not isinstance(item, dict) or set(item) != {"fact", "interpretation"} or not isinstance(item["fact"], str):
            raise ValueError("invalid_body_relationship_choice")
        row = local_facts.get(item["fact"])
        if (not row or row["metric"] in metrics
                or item["interpretation"] != _MEANINGS[row["status"]]):
            raise ValueError("invalid_body_relationship_interpretation")
        metrics.add(row["metric"])
        result.append({**row, "interpretation": item["interpretation"], "selection": item["fact"]})
    return result
