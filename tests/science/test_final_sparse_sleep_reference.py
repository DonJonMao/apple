"""B1: sparse comparison uses the actual quartile, not every reference night."""
from healthzip.analytics.sleep_strength import _reference, _summary


def episode(day, minutes):
    return {"protocol": ["watch", "watch-1", "same-protocol", "1"], "classification": "main", "episode_complete": True,
        "episode_id": day, "date": day, "event_start": day + "T00:00:00+08:00", "event_end": day + "T08:00:00+08:00",
        "value": minutes, "n": 1, "source_record_ids": [day], "source_revisions": [], "available_at": day + "T08:01:00+08:00"}


def group_for(minutes, references=(300, 500)):
    current = episode("2026-11-17", minutes)
    reference = _reference(current, [episode("2026-11-15", references[0]), episode("2026-11-16", references[1]), current], "Asia/Shanghai", 28)
    row = {"date": "2026-11-17", "reps": 10, "rir": 2, "classification": reference["position"], "reference": reference}
    buckets = {label: {"session_count": int(label == reference["position"]), "distinct_sleep_events": 1,
        "reps": [10], "median_reps": 10} for label in ("shorter", "typical")}
    group = {"rows": [row], "groups": buckets, "sleep_definition": "main", "sleep_episode_complete": True,
        "distinct_sleep_events": 1, "title": "合成卧推", "candidate_session_count": 1, "load": 30, "load_unit": "kg", "counterexamples": []}
    return reference, _summary(group)


def test_two_night_sparse_reference_uses_q1_and_actual_shorter_count():
    reference, summary = group_for(340)
    assert reference["quartiles"] == [350, 400, 450] and reference["value"] == 400
    assert reference["position"] == "shorter"
    assert "低于这两晚参考的下四分位数 350 分钟" in summary
    assert "参考覆盖 2/28 天" in summary
    assert "短于 1/2 晚" in summary
    assert "短于已记录的 2 次参考" not in summary


def test_q1_boundary_stays_in_the_closed_reference_range():
    reference, summary = group_for(350)
    assert reference["position"] == "typical"
    assert "参考四分位范围" in summary and "低于这两晚" not in summary


def test_zero_or_one_reference_does_not_invent_quartiles():
    current = episode("2026-11-17", 340)
    for references in ([], [episode("2026-11-16", 500)]):
        reference = _reference(current, [*references, current], "Asia/Shanghai", 28)
        assert reference["recorded_days"] == len(references)
        assert reference["quartiles"] is None and reference["position"] == "reference_unavailable"


def test_changed_reference_values_change_the_statistic_and_comparison_text():
    reference, summary = group_for(310, references=(250, 550))
    assert reference["quartiles"] == [325, 400, 475]
    assert "下四分位数 325 分钟" in summary and "短于 1/2 晚" in summary
    assert "下四分位数 350 分钟" not in summary
