"""Per-session body references keep source and historical visibility boundaries."""
from collections import Counter

from healthzip.analytics import muscle_judgment

SOURCE = ["合成手表", "固定设备", "晨间协议"]
METRIC = "resting_heart_rate_bpm"


def observation(identity, day, value, *, arrival=None, source=SOURCE, ended=None):
    at = ended or day + "T07:30:00+08:00"
    return {"id": identity, "metric": METRIC, "value": value, "unit": "bpm", "end": at,
            "available_at": arrival or day + "T07:35:00+08:00", "source_identity": source,
            "known_before_training": True}


def test_references_reuse_session_work_but_preserve_arrival_and_midnight(monkeypatch):
    first = observation("first", "2026-11-01", 60)
    late = observation("late", "2026-11-02", 80, arrival="2026-11-04T08:00:00+08:00")
    current = observation("current", "2026-11-03", 65)
    missing = {**observation("missing", "2026-10-31", 100), "available_at": None}
    other = observation("other", "2026-11-01", 150, source=["另一手表", "另一设备", "晨间协议"],
                        ended="2026-11-01T07:31:00+08:00")
    body = [{"metric": METRIC, "source_identity": SOURCE,
             "points": [{"date": "2026-10-31", "observations": [missing]},
                        {"date": "2026-11-01", "observations": [first]},
                        {"date": "2026-11-02", "observations": [late]},
                        {"date": "2026-11-03", "observations": [current]}]},
            {"metric": METRIC, "source_identity": other["source_identity"],
             "points": [{"date": "2026-11-01", "observations": [other]}]}]
    contexts = {"sessions": {
        "one": {"date": "2026-11-03", "training_started_at": "2026-11-03T18:00:00+08:00", "physiology": [current]},
        "two": {"date": "2026-11-05", "training_started_at": "2026-11-05T18:00:00+08:00", "physiology": [current]},
    }}
    rows = [{"id": str(i), "revision": 1, "session_id": "one", "date": "2026-11-03", "comparison_eligible": True}
            for i in range(30)]
    rows += [{"id": "cross-midnight", "revision": 1, "session_id": "one", "date": "2026-11-04", "comparison_eligible": True},
             {"id": "later-session", "revision": 1, "session_id": "two", "date": "2026-11-05", "comparison_eligible": True}]
    parses = Counter()
    real = muscle_judgment.instant

    def counted(value):
        parses[value] += 1
        return real(value)

    monkeypatch.setattr(muscle_judgment, "instant", counted)
    muscle_judgment._apply_context(rows, None, contexts, body_series=body)
    reference = rows[0]["physiology"][0]["personal_reference"]
    assert reference["days"] == 1 and reference["median"] == 60
    assert reference["record_refs"] == ["first"]
    assert all(row["physiology"][0]["personal_reference"] == reference for row in rows[:30])
    midnight = rows[-2]["physiology"][0]["personal_reference"]
    assert midnight["median"] == 62.5 and set(midnight["record_refs"]) == {"first", "current"}
    later = rows[-1]["physiology"][0]["personal_reference"]
    assert later["days"] == 3 and later["median"] == 65
    assert set(later["record_refs"]) == {"first", "late", "current"}
    # Thirty original groups in one session do not reparse the complete body
    # history. The irrelevant source is never projected into this reference.
    assert parses[first["end"]] == parses[late["end"]] == parses[current["end"]] == 1
    assert parses[other["end"]] == 0


def test_reference_requires_end_strictly_before_and_arrival_no_later_than_training():
    at = "2026-11-03T18:00:00+08:00"
    arrival_equal = observation("arrival-equal", "2026-11-01", 61, arrival=at)
    ending_equal = observation("ending-equal", "2026-11-02", 120, ended=at)
    current = observation("current", "2026-11-03", 65)
    rows = [{"id": "set", "revision": 1, "session_id": "one", "date": "2026-11-03", "comparison_eligible": True}]
    context = {"sessions": {"one": {"date": "2026-11-03", "training_started_at": at, "physiology": [current]}}}
    body = [{"metric": METRIC, "source_identity": SOURCE,
             "points": [{"date": "2026-11-01", "observations": [arrival_equal]},
                        {"date": "2026-11-02", "observations": [ending_equal]}]}]
    muscle_judgment._apply_context(rows, None, context, body_series=body)
    reference = rows[0]["physiology"][0]["personal_reference"]
    assert reference["days"] == 1 and reference["median"] == 61
    assert reference["record_refs"] == ["arrival-equal"]
