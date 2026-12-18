"""Build expectations from the actual synthetic writes, never from report graph membership."""

import sqlite3
from contextlib import closing

import pytest

from tests.integration.test_highlight_scope_4292 import sign as sign
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, PULLDOWN, ROW


def inputs(extra=False, alternative=False):
    exercise, neighbour = (INCLINE, FLY) if alternative else (ROW, PULLDOWN)
    for n, day in enumerate((2, 8, 14, 20) if alternative else (3, 10, 17, 24)):
        reps = [8 + n, 8, 8 - int(n == 3), 8 - min(n, 2)]
        if alternative:
            reps = [a + 2 for a in reps]
        yield (
            day,
            [
                (neighbour, 6, [10, 10, 10 - max(0, n - 1)]),
                (exercise, 20 if alternative else 5, reps, 3 - n, 180 + 60 * n),
            ],
        )
    if extra:
        yield 27, [(BENCH, 55, [7])]


def originals():
    with closing(sqlite3.connect("file:cases.db?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        return {
            r["set_uuid"]: dict(r)
            for r in con.execute(
                "SELECT * FROM strength_set WHERE set_type='work' AND completion_state='completed' ORDER BY ended_at"
            )
        }


@pytest.mark.parametrize("extra", [False, True])
@pytest.mark.parametrize("alternative", [False, True])
def test_every_visible_distribution_has_only_its_own_exercise(sign, extra, alternative):
    summary, _, opening = sign(inputs(extra, alternative))
    rows = originals()
    name = INCLINE if alternative else ROW
    task = {k: r for k, r in rows.items() if r["exercise_id"] == name}
    total = sum(r["reps"] for r in task.values()) // 4
    assert len(task) == 16 and len(rows) == 28 + extra
    claims = [
        c for c in summary["brief_claims"] if c["role"] == "finding" and f"{total} 次" in c["text"]
    ]
    assert claims
    for c in claims:
        actual = [k for i in c["evidence"] for k in summary["evidence"][i]["refs"]]
        assert len(actual) == len(set(actual)) == len(task)
        assert set(actual) == task.keys()
    assert opening.count(f"{total} 次") == 1
    doc = summary["month_document"]
    assert "".join(x["text"] for x in doc["layout"]["finding"]) == summary["brief"]["finding"]
    (card,) = [f for f in doc["facts"].values() if f["kind"] == "task" and f["subjects"] == [name]]
    assert card["refs"] == list(task) and card["values"]["totals"] == [total] * 4
    assert card["values"]["vectors"] == [
        day[1][1][2] for day in list(inputs(extra, alternative))[:4]
    ]
    (tail,) = [f for f in doc["facts"].values() if f["kind"] == "decline"]
    assert (
        tail["refs"]
        == [
            k
            for k, r in rows.items()
            if r["exercise_id"] not in {name, BENCH} and r["set_number"] == 3
        ][-3:]
    )
    assert tail["values"]["sequence"] == [10, 9, 8]


def test_unchanged_result_still_has_execution_context(sign):
    days = [(d, [(BENCH, 55, [6] * 3, 3 - i, 90 + 30 * i)]) for i, d in enumerate((1, 7, 19, 27))]
    days[-1][1].append((FLY, 3, [9]))
    s, _, opening = sign(days)
    assert "3→0" in opening and "90→180" in opening
    assert s["brief"]["finding"] in opening


def test_later_auxiliary_reordering_does_not_break_first_task(sign):
    days = []
    for i, d in enumerate((1, 7, 19, 27)):
        others = [(INCLINE, 20, [9, 9]), (FLY, 4, [10, 10])]
        if i >= 2:
            others.reverse()
        days.append((d, [(BENCH, 55 + 2 * i, [7] * 3, 3 - i, 100 + 30 * i), *others]))
    s, _, opening = sign(days)
    assert "55→61 kg" in opening and "3→0" in opening and "100→190" in opening
    assert s["brief"]["finding"] in opening


def test_document_rejects_corruption_before_sealing(sign, monkeypatch):
    """Inject before the document or its checksum exists, exercise the live signing path."""
    from copy import deepcopy

    from healthzip.workflows import monthly_facts as m

    original = m.freeze_document
    captured = []

    def capture(s, multi, calendar):
        captured.append((deepcopy(s), multi, calendar))
        original(s, multi, calendar)

    monkeypatch.setattr(m, "freeze_document", capture)
    summary, _, _ = sign(inputs())
    base, multi, calendar = captured.pop()
    assert "document_seal" not in base and "month_document" not in base
    m.validate_document(summary)
    raw = originals()
    row = [k for k, r in raw.items() if r["exercise_id"] == ROW]
    pull = [k for k, r in raw.items() if r["exercise_id"] == PULLDOWN]
    assert raw[row[-1]]["rir"] == 0 and raw[row[0]]["rest_recorded_s"] is None

    def record(s, u):
        return next(p for p in s["records"] if p["id"] == u)

    def exercise(s):
        return next(p for p in s["graph"]["scopes"][0]["progress"] if p["exercise_id"] == ROW)

    def claim(s):
        return next(c for c in s["brief_claims"] if c.get("run_refs") == row)

    def primary(s):
        return s["graph"]["scopes"][0]["highlight"]

    def inject(change, reason):
        draft = deepcopy(base)
        change(draft)
        with pytest.raises(ValueError, match=reason):
            original(draft, multi, calendar)
        assert "document_seal" not in draft

    inject(lambda s: claim(s).update(run_refs=row[1:] + pull[:1]), "claim_range")
    inject(lambda s: claim(s).update(run_refs=row + pull), "claim_range")
    inject(lambda s: exercise(s).update(refs=row[1:] + [row[-1]]), "task_members")
    inject(lambda s: exercise(s)["vectors"][2].__setitem__(1, 17), "vector")
    inject(
        lambda s: exercise(s)["rows"][0].update(
            session_exercise_id=raw[pull[0]]["session_exercise_id"]
        ),
        "instance",
    )
    inject(lambda s: record(s, row[0]).update(revision=123), "身份或修订")
    inject(lambda s: record(s, row[0]).update(date=raw[row[4]]["set_date"]), "monthly_fact_date")
    inject(lambda s: record(s, row[0]).update(load_unit="kg"), "单位")
    inject(lambda s: record(s, row[-1]).update(rir=None), "source_rir")
    inject(lambda s: record(s, row[0]).update(rest_seconds=180), "source_rest_seconds")
    inject(lambda s: primary(s).update(refs=pull[2::3]), "decline_range")
    inject(lambda s: claim(s)["evidence"].extend(claim(s)["evidence"]), "claim_links")
    inject(lambda s: record(s, row[0]).update(available_at="2027-09-01T00:00:00Z"), "availability")
    inject(lambda s: s["brief"].update(finding=""), "layout_finding")
    inject(lambda s: s["records"].pop(), "inventory")
    inject(lambda s: exercise(s)["execution"][0].update(covered=0), "execution_coverage")
    inject(lambda s: s["graph"]["scopes"][0]["rows"][0]["qualified_edges"].clear(), "edge_set")

    def swap_source(draft):
        foreign = next(
            e for e in draft["evidence"] if e["role"] == "finding" and pull[0] in e["refs"]
        )
        foreign["refs"][0] = row[0]

    # A changed full series is already inconsistent with the independent
    # body membership index. Also exercise the narrower claim-only guard
    # where there is no change to the directory or the body membership.
    bad = deepcopy(base)
    swap_source(bad)
    with pytest.raises(ValueError, match="series_source"):
        m._Document(bad).evidence()
    inject(swap_source, "body_observation_membership")

    def swap_excerpt(draft):
        excerpt = next(
            e for e in draft["evidence"] if e.get("claim_only") and e["role"] == "finding"
        )
        excerpt["refs"][0] = row[0]

    inject(swap_excerpt, "series_source")
    inject(lambda s: s["graph"]["scopes"][0]["progress"].clear(), "directory")
    original(base, multi, calendar)
    m.validate_document(base)
    assert base["document_seal"] == summary["document_seal"]
    base["brief"]["finding"] = "changed"
    with pytest.raises(ValueError, match="changed_after_validation"):
        m.validate_document(base)


def test_frozen_routes_do_not_depend_on_sentence_matching_or_ordinal(sign):
    import re
    from html import unescape
    from urllib.parse import parse_qs, urlsplit

    from healthzip.ui.report_observations import _claim_links
    from healthzip.workflows.monthly_facts import resolve_route, route_for

    s, _, _ = sign(inputs())
    doc = s["month_document"]
    parts = doc["layout"]["finding"]
    assert len(parts) >= 3
    ids = [p["fact_id"] for p in parts]
    assert len(ids) == len(set(ids))
    for p, t in zip(parts[:3], ["甲 <乙>", "甲", "甲 <乙>"], strict=True):
        p["text"] = t
    parts.insert(1, dict(text="，", fact_id=None))
    for _ in range(2):
        parts.reverse()
        html = _claim_links({"report_id": "issue-a"}, s, "finding")
        links = [parse_qs(urlsplit(unescape(x)).query) for x in re.findall('href="([^"]+)"', html)]
        expected = [p["fact_id"] for p in parts if p["fact_id"]]
        assert [resolve_route("issue-a", doc, q["finding"][0]) for q in links] == expected
        assert html.count("甲 &lt;乙&gt;") == 2
        for q in links:
            token = q["finding"][0]
            assert q["report"] == ["issue-a"]
            assert resolve_route("issue-b", doc, token) is None
            assert resolve_route("issue-a", doc, token.replace("finding", "action")) is None
            assert resolve_route("issue-a", dict(doc, version="future"), token) is None
    token = route_for("issue-a", doc, ids[0])
    for invalid in ("claim-0", "0", "all-finding", token[:-1], token.replace(ids[0], ids[1]), None):
        assert resolve_route("issue-a", doc, invalid) is None


def test_repeated_runs_keep_turns_dates_and_receipts(sign):
    values = [10] * 7 + [12] + [10] * 6 + [9, 11]
    days = [(day, [(BENCH, 55, [n])]) for day, n in enumerate(values, 1)]
    s, _, _ = sign(days)
    item = s["graph"]["scopes"][0]["progress"][0]
    assert item["vectors"] == [[v] for v in values]
    assert all(token in item["title"] for token in ("连续 7 场", "连续 6 场", "12", "9→11"))
    assert len(item["rows"]) == len(values)
    assert s["overview"]["highlights"][0]["label"] == "末次回升"
