"""The unit of an exchange decision is an observation, relative to the accepted source."""

from contextlib import ExitStack, closing
from itertools import product

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import
from healthzip.training.offline_basis import decision_state
from healthzip.training.service import _session_snapshot


def test_all_rating_branches_are_whole_observations():
    def fields(score, scale):
        return {"session_rpe": score, "session_rpe_scale": scale}

    scores = [fields(n, s) for n in range(6, 11)
              for s in ("cr10", "Foster_modified_CR10", "borg6_20", "rir_rpe10")]
    for base, local, source in product(scores, repeat=3):
        merged, disputed = _session_snapshot(base, local, source)
        assert bool(disputed) == (source != base and local != base and source != local)
        assert merged == (local if base == source else source)


@pytest.mark.parametrize("base,local,source", [
    ({"duration_seconds": 30, "duration_protocol": "elapsed"},
     {"duration_seconds": 45}, {"duration_protocol": "user_elapsed_including_rest"}),
    ({"session_rpe": 7, "session_rpe_scale": "cr10", "session_rpe_collected_at": "2026-01-22T13:10:00Z"},
     {"session_rpe_collected_at": "2026-01-22T13:20:00Z"}, {"session_rpe": None, "session_rpe_scale": None}),
    ({"started_at": "2026-01-22T11:10:00Z", "ended_at": "2026-01-22T12:10:00Z"},
     {"started_at": "2026-01-22T11:20:00Z"}, {"ended_at": "2026-01-22T12:20:00Z"}),
])
def test_independent_answers_survive_a_coupled_conflict(base, local, source):
    proposed, disputed = _session_snapshot(base, {**base, **local, "notes": "local"}, {**base, **source})
    assert proposed == {**base, **source, "notes": "local"}
    assert set(disputed) == {(key,) for key in local.keys() | source.keys()}


def _edit(svc, **changes):
    svc.update_session("day", changes, base_revision=svc.get_session("day")["revision"])


@pytest.fixture(params=["json", "csv"])
def transfer(tmp_path, request):
    with ExitStack() as stack:
        src, dst = [TrainingService(stack.enter_context(closing(Repository(tmp_path / (n + ".db")))))
                    for n in ("source", "target")]

        def send():
            path = export_training(src.repo, tmp_path / ("file." + request.param))
            result = import_training(dst.repo, path, preview=preview_import(path, repo=dst.repo))
            assert not result["invalid"], result
            return result["conflicted"]

        src.start_session("Push", session_id="day")
        src.end_session("day", session_rpe=8, rpe_scale="borg6_20", feedback={"survey": {"rating": 8}})
        assert send() == 0
        yield src, dst, send


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_snapshot_does_not_mix_score_and_scale(transfer, choice):
    src, dst, send = transfer
    _edit(src, session_rpe_scale="cr10")
    _edit(dst, session_rpe=9, notes="preserve")

    def score(row):
        return row["session_rpe"], row["session_rpe_scale"], row["notes"]

    assert send() == send() == 1
    assert score(dst.get_session("day")) == (9, "borg6_20", "preserve")
    item, = dst.list_conflicts()
    preview = decision_state(dst, item["id"])
    assert "逐项合并" in preview["preview_warning"]
    assert score(preview["candidate"]) == (8, "cr10", "preserve")
    dst.resolve_conflict(item["id"], choice=choice, decision_basis=preview["decision_basis"])
    assert send() == 0
    assert score(dst.get_session("day")) == (
        (8, "cr10", "preserve") if choice == "apply_proposed" else (9, "borg6_20", "preserve")
    )


@pytest.mark.parametrize("decide_old", ["before_arrival", "before_latest", "after_latest"])
def test_intermediate_proposals_cannot_erase_an_independent_answer(transfer, decide_old):
    src, dst, send = transfer
    _edit(dst, feedback={"survey": {"rating": 9, "note": "local"}})
    _edit(src, feedback={"survey": {"rating": 10}})
    assert send() == 1
    old, = dst.list_conflicts()
    oid = old["id"]
    if decide_old == "before_arrival":
        dst.resolve_conflict(oid, choice="keep_current")
    _edit(src, notes="next")
    assert send() == 1
    if decide_old != "before_arrival":
        state = decision_state(dst, oid)
        assert state["allowed_decisions"] == ["keep_current"] and state["preview_warning"]
        for request in ({}, {"decision_basis": state["decision_basis"]}):
            with pytest.raises(TrainingError):
                dst.resolve_conflict(oid, choice="apply_proposed", **request)
        if decide_old == "before_latest":
            dst.resolve_conflict(oid, choice="keep_current", decision_basis=state["decision_basis"])
    latest, = [item for item in dst.list_conflicts() if item["id"] != oid]
    view = decision_state(dst, latest["id"])
    expected = {"survey": {"rating": 10, "note": "local"}}
    assert view["candidate"]["feedback"] == expected
    dst.resolve_conflict(latest["id"], choice="apply_proposed", decision_basis=view["decision_basis"])
    if decide_old == "after_latest":
        dst.resolve_conflict(oid, choice="keep_current", decision_basis=decision_state(dst, oid)["decision_basis"])
    assert not dst.list_conflicts()
    assert send() == 0
    _edit(src, notes="another")
    assert send() == 0
    current = dst.get_session("day")
    assert current["notes"] == "another" and current["feedback"] == expected


def test_old_receipts_cannot_treat_an_unaccepted_proposal_as_the_base(transfer):
    src, dst, send = transfer
    _edit(dst, feedback={"survey": {"rating": 9, "note": "local"}})
    _edit(src, feedback={"survey": {"rating": 10}})
    assert send() == 1
    old, = dst.list_conflicts()
    # Older installations retained only the last incoming fields, even when still pending.
    dst.conn.execute(
        "UPDATE training_import_record SET raw_json=json_remove(raw_json,'$.applied_record') "
        "WHERE source_uuid='session:day'"
    )
    dst.conn.commit()
    _edit(src, notes="next")
    assert send() == 1
    latest, = [item for item in dst.list_conflicts() if item["id"] != old["id"]]
    view = decision_state(dst, latest["id"])
    assert "整份" in view["preview_warning"]
    assert view["differences"]["feedback"] == [
        {"survey": {"rating": 9, "note": "local"}}, {"survey": {"rating": 10}},
    ]
    dst.resolve_conflict(latest["id"], choice="keep_current", decision_basis=view["decision_basis"])
    assert dst.get_session("day")["feedback"] == {"survey": {"rating": 9, "note": "local"}}


def test_read_only_diagnostic_flags_only_a_mixed_automatic_write(transfer, monkeypatch):
    from healthzip.training import exchange
    from healthzip.training.diagnostic import diagnose

    src, dst, send = transfer
    _edit(src, notes="updated")
    _edit(dst, session_rpe=9)
    assert send() == 0
    assert diagnose(dst.conn)["review"]["mixed_observations"] == []

    # Replay the old field-wise merge on synthetic records without changing stored history.
    def historical_merge(base, local, source):
        return {k: local[k] if v == base[k] else v for k, v in source.items()}, []

    monkeypatch.setattr(exchange, "_session_snapshot", historical_merge)
    _edit(src, session_rpe_scale="cr10")
    assert send() == 0
    dst.conn.execute("PRAGMA query_only=ON")
    finding, = diagnose(dst.conn)["review"]["mixed_observations"]
    assert finding["session_uuid"] == "day"
    assert [(finding[k]["session_rpe"], finding[k]["session_rpe_scale"])
            for k in ("before", "source", "saved")] == [(9, "borg6_20"), (8, "cr10"), (9, "cr10")]
