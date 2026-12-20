"""Independent ledger for training edges, with deterministic exposure mutations."""
from contextlib import closing
from copy import deepcopy

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.month_body_facts import validate_body
from tests.synthetic_arrival import fixture_sql


def _pulse(repo, day, value, suffix=""):
    stamp = f"2026-11-{day:02}T08:00:00+08:00"
    sample = dict(id=stamp + suffix, type="HKQuantityTypeIdentifierRestingHeartRate", value=value,
                  unit="count/min", start=stamp, end=stamp, sourceName="clock" + suffix,
                  device="watch" + suffix, sourceVersion="1", protocol_id="morning")
    revision = repo.one("SELECT coalesce(max(revision_id), 0) FROM source_revision")[0]
    assert import_json_payload({"samples": [sample]}, repo, source_name="synthetic", source_kind="canonical").new == 1
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id>?", (stamp, revision))
    repo.conn.commit()


@pytest.fixture
def sign(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def run(reps, nights, pulse=(), *, other=(), effort=()):
        with closing(f.Repository(tmp_path / "session.db")) as repo:
            for values, source in ((pulse, ""), (other, "B")):
                for i, value in enumerate(values):
                    if value is not None:
                        _pulse(repo, 3 + i * 4, value, source)
            rows = [dict(day=3 + i * 4, hour=18, sleep=night, entries=[(f.B, [rep])],
                         rir=effort[i] if effort else 2)
                    for i, (rep, night) in enumerate(zip(reps, nights, strict=True))]
            f.make(repo, rows)
            sets = repo.rows("SELECT set_uuid, revision, reps FROM strength_set ORDER BY ended_at")
            assert [r["reps"] for r in sets] == list(reps)
            report, summary = f.issue(repo, f.MONTH_CUTOFF)
            assert f.load_report(repo, report["report_id"])["markdown"] == report["markdown"]
            text = summary["brief"]["body"]
            assert text in report["markdown"] and "不能" in text
            return text, summary, sets

    return run


@pytest.mark.parametrize("last", [61, 69])
@pytest.mark.parametrize("first", [False, True])
def test_signal_intersection_precedes_the_direction_of_the_last_drop(sign, first, last):
    pulse = [62, 68, 63, last] if first else [None, None, 63, last]
    text, summary, sets = sign([10, 9, 10, 8], [450, 415, None, None], pulse)
    assert "450→415" in text and "10→9" in text
    assert f"63→{last}" in text and "11/11→11/15" in text and "10→8" in text
    assert "不一致" not in text
    if first:
        assert "共同对照 1 对" in text and "62→68" in text and "静息心率升高" in text
    else:
        assert "共同对照 0 对" in text and "不同" in text and "也伴随" not in text
    joint = summary["body_review"]["joint_pairs"]
    assert len(joint) == int(first)
    for item in joint:
        sleep, heart = [summary["evidence"][item[metric]] for metric in ["sleep", "pulse"]]
        assert sleep["refs"] == heart["refs"] == [r["set_uuid"] for r in sets[:2]]
        assert sleep["revisions"] == heart["revisions"] == [r["revision"] for r in sets[:2]]
        assert sleep["body_refs"] != heart["body_refs"]
        assert {item["sleep"], item["pulse"]} <= set(summary["brief_links"]["body"])


def test_conflicting_protocols_cannot_vote_or_replace_a_valid_sleep_edge(sign):
    text, summary, _ = sign([10, 9], [450, 415], [62, 68], other=[62, 60])
    assert "450→415" in text and "来源" in text and "分开" in text
    assert "静息心率升高" not in text and not summary["body_review"]["joint_pairs"]
    pulse = [summary["evidence"][i] for i in summary["brief_links"]["body"]
             if summary["evidence"][i]["metric"] == "resting_heart_rate_bpm"]
    assert sorted(e["body_values"] for e in pulse) == [[62, 60], [62, 68]]


def test_mutating_only_joint_coverage_cannot_be_sealed(sign):
    text, summary, _ = sign([10, 9, 8], [450, 415, 440], [62, 68, 60])
    assert "共同对照 2 对" in text and "反例" in text
    draft = deepcopy(summary)
    assert len(draft["body_review"]["joint_pairs"]) == 2
    draft["body_review"]["joint_pairs"][0]["pulse"] = draft["body_review"]["joint_pairs"][1]["pulse"]
    with pytest.raises(ValueError, match="body_observation_"):
        validate_body(draft)


@pytest.mark.parametrize(("reps", "nights", "effort"), [
    ([7, 8, 9, 8], [420, 430, 410, 395], []),
    ([8, 8, 9, 8], [420, 420, 410, 395], []),
    ([7, 8, 9, 8], [420, 430, 440, 395], []),
    ([7, 8, 9, 8], [420, 430, 440, 455], []),
    ([7, 8, 9, 8], [420, 430, 410, 425], []),
    ([7, 8, 9, 10, 8], [420, 430, None, 410, 425], []),
    ([7, 8, 9, 8], [420, 430, 410, 395], [3, 1, 1, 1]),
    ([6, 7, 8, 9, 8], [420, 430, 440, 410, 395], []),
])
def test_all_counted_pairs_have_exact_signed_endpoints(sign, reps, nights, effort):
    text, summary, sets = sign(reps, nights, effort=effort)
    starts = [i for i in reversed(range(len(nights)-1))
              if nights[i] is not None and nights[i+1] is not None]
    links = summary["brief_links"]["body"]
    assert len(links) == len(starts) and f"{len(starts)} 次相邻" in text
    assert text.count("不能判断整体恢复") <= 1
    scope, = summary["graph"]["scopes"]
    doc = summary["month_document"]
    part, = doc["layout"]["body"]
    assert doc["facts"][part["fact_id"]]["sources"] == [doc["evidence"][i] for i in links]
    for i, index, pair in zip(starts, links, scope["body_pairs"], strict=True):
        evidence = summary["evidence"][index]
        assert evidence["refs"] == pair["refs"] == [s["set_uuid"] for s in sets[i:i+2]]
        assert evidence["revisions"] == [s["revision"] for s in sets[i:i+2]]
        assert evidence["body_values"] == nights[i:i+2]
        assert evidence["outcome_values"] == reps[i:i+2]
        assert all(evidence["body_revisions"])
    if effort:
        assert "自报余力" in text and "3→1" in text


def test_unrelated_area_retains_its_own_trajectory_and_signed_groups(tmp_path, monkeypatch):
    from tests.muscle_judgment_fixture import BACK

    monkeypatch.chdir(tmp_path)
    original = f._selection

    def choose(target, position):
        return original(target if position else BACK, position)

    monkeypatch.setattr(f, "_selection", choose)
    with closing(f.Repository(tmp_path / "areas.db")) as repo:
        ids = f.make(repo, [dict(day=3 + 4*i, hour=18, sleep=night,
                                 entries=[(f.B, [value]), (f.I, [10])])
                            for i, (value, night) in enumerate([(7, 420), (8, 430), (9, 440), (8, 455)])])
        _, summary = f.issue(repo, f.MONTH_CUTOFF)
    assert len(summary["graph"]["scopes"]) == 2
    for area in summary["graph"]["scopes"]:
        offset = 0 if area["target_id"] == f.CHEST else 1
        pairs = [summary["evidence"][i] for i in area["local_body"]["evidence"]]
        assert [e["refs"] for e in pairs] == [[ids[i+offset], ids[i+offset+2]] for i in [4, 2, 0]]
    doc = summary["month_document"]
    wanted = {"sleep": {0, 1, 2, 3, 4, 5}, "counterexamples": {4}, "latest": {4}, "falls": {4}}
    for name, starts in wanted.items():
        sources = doc["facts"][doc["body_groups"][name]]["sources"]
        assert {tuple(doc["facts"][key]["refs"]) for key in sources} == {(ids[i], ids[i+2]) for i in starts}
    one, two = summary["graph"]["scopes"]
    one["local_body"], two["local_body"] = two["local_body"], one["local_body"]
    with pytest.raises(ValueError, match="body_observation_"):
        validate_body(summary)
