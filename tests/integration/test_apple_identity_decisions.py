"""Apple identity, decisions and provenance from XML through published revisions."""

import sqlite3
from contextlib import closing
from itertools import permutations
from xml.etree.ElementTree import SubElement

import pytest

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db import apple_history, workspace
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.apple_intervals import pending_intervals, resolve_interval
from healthzip.db.repository import REPOSITORY_MIGRATION_REVISION, Repository
from healthzip.db.temporal_schema import latest_visible_source, samples_as_of
from healthzip.quality.coverage import inventory, readiness
from healthzip.ui.body_pages import weight_summaries
from tests.integration.test_apple_intervals import upload
from tests.integration.test_apple_measurement_review_426 import AT, NOW, OTHER, UID, WINDOW, _import


def weigh(repo, kg, uid=UID, sync="home", hour="18:00"):
    def build(xml):
        row = SubElement(xml, "Record", type="HKQuantityTypeIdentifierBodyMass", sourceName="Home",
                         device="scale", unit="kg", value=str(kg), uuid=uid,
                         startDate=AT % hour, endDate=AT % hour)
        if sync:
            SubElement(row, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=sync)

    assert _import(repo, build).status == "completed"


def choose_80(repo):
    review, = pending_weights(repo)
    choice, = [v["fingerprint"] for v in review["variants"] if v["kg"] == 80]
    resolve_weight(repo, review["token"], choice)


@pytest.mark.parametrize("sync", ["scale", None])
@pytest.mark.parametrize("order", [(80, 82), (82, 80)])
def test_confirmed_independent_measures_reach_both_views(tmp_path, order, sync):
    with closing(Repository(tmp_path / "scale.db")) as repo:
        for kg in order:
            weigh(repo, kg, sync=sync)
        review, = pending_weights(repo)
        resolve_weight(repo, review["token"], "independent")
        for kg in reversed(order):
            weigh(repo, kg, sync=sync)
        assert not pending_weights(repo)
        group, = weight_summaries(analyze_workspace(repo, "体重", **WINDOW, cutoff_time=NOW))
        metric = analyze_body_metric(repo, "body_mass_kg", **WINDOW, cutoff_time=NOW)
        assert [(d["n"], d["kg"]) for d in group["days"]] == [(2, 81)]
        assert [(p["n"], p["value"]) for s in metric["value"]["streams"] for p in s["points"]] == [(2, 81)]


@pytest.mark.parametrize("selected", [UID, OTHER])
def test_rejected_version_is_a_link_never_a_new_candidate(tmp_path, selected):
    with closing(Repository(tmp_path / "aliases.db")) as repo:
        weigh(repo, 82)
        weigh(repo, 80, uid=selected)
        choose_80(repo)
        rejected = repo.one("SELECT fingerprint FROM health_sample WHERE record_status='superseded'")[0]
        weigh(repo, 82, sync=None)
        review, = pending_weights(repo)
        assert sorted(v["kg"] for v in review["variants"]) == [80, 82]
        assert all(v["fingerprint"] != rejected for v in review["variants"])
        assert not samples_as_of(repo, NOW)
        weigh(repo, 83, sync="other")
        with pytest.raises(ValueError, match="stale_weight_review"):
            resolve_weight(repo, review["token"], "independent")
        choose_80(repo)
        weigh(repo, 82)
        weigh(repo, 82, sync=None)
        weigh(repo, 82, sync=None, hour="19:00")
        assert not pending_weights(repo)
        assert sorted(r["raw_value"] for r in samples_as_of(repo, NOW)) == ["80", "82"]


def test_weight_upgrade_atomic_and_idempotent(tmp_path, monkeypatch):
    path = tmp_path / "prior.db"
    # The previous importer looked only at the sync key when present.
    aliases = apple_history._weight_aliases
    with monkeypatch.context() as m, closing(Repository(path)) as repo:
        m.setattr(apple_history, "_weight_aliases", lambda r: list(aliases(r))[:1])
        weigh(repo, 82)
        weigh(repo, 80)
        choose_80(repo)
        weigh(repo, 82, sync=None)
        for kg in (77, 78):
            weigh(repo, kg, hour="12:00")
        review, = pending_weights(repo)
        resolve_weight(repo, review["token"], "independent")
        assert len(samples_as_of(repo, NOW)) == 4
        previous = repo.rows("SELECT * FROM source_revision ORDER BY revision_id")
        choices = repo.rows("SELECT * FROM apple_weight_decision ORDER BY rowid")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("UPDATE schema_meta SET value='17' WHERE key='repository_migration_revision'")
        conn.commit()
    migrate = apple_history.migrate_weight_aliases

    def interrupt(conn):
        migrate(conn)
        raise RuntimeError("interruption")

    with monkeypatch.context() as m, pytest.raises(RuntimeError, match="interruption"):
        m.setattr(apple_history, "migrate_weight_aliases", interrupt)
        Repository(path)
    assert workspace.inspect(path)["revision"] == 17
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT count(*) FROM source_revision").fetchone()[0] == len(previous)
    for _ in range(2):
        with closing(Repository(path)) as repo:
            assert workspace.inspect(path)["revision"] == REPOSITORY_MIGRATION_REVISION
            assert [r["raw_value"] for r in samples_as_of(repo, NOW)] == ["77", "78"]
            review, = pending_weights(repo)
            assert sorted(v["kg"] for v in review["variants"]) == [80, 82]
            current = repo.rows("SELECT * FROM source_revision ORDER BY revision_id")
            assert len(current) == len(previous) + 2 and current[:len(previous)] == previous
            assert repo.rows("SELECT * FROM apple_weight_decision ORDER BY rowid") == choices


@pytest.mark.parametrize("order", tuple(permutations("ABC")))
def test_conflicting_uuid_stays_pending_despite_another_uuid_reusing_sync(tmp_path, order):
    with closing(Repository(tmp_path / "watch.db")) as repo:
        for variant in order:
            length = 40 if variant == "B" else 50
            upload(repo, 1, length, length * 10, uuid=OTHER if variant == "C" else UID,
                   key="new" if variant == "B" else "first", start="08:15" if variant == "C" else "23:15")
        review, = pending_intervals(repo)
        assert sorted(r["duration_seconds"] for r in review["rows"]) == [2400, 3000]
        assert {r["source_record_id"] for r in review["rows"]} == {UID}
        assert [r["source_record_id"] for r in samples_as_of(repo, NOW, "workout")] == [OTHER]
        chosen, = [r["id"] for r in review["rows"] if r["duration_seconds"] == 2400]
        resolve_interval(repo, review["token"], chosen)
        assert sorted(r["duration_seconds"] for r in samples_as_of(repo, NOW, "workout")) == [2400, 3000]


@pytest.mark.parametrize("independent", [True, False])
def test_cross_source_decision_covers_exact_visible_parents_and_children(tmp_path, independent):
    db = tmp_path / "sources.db"
    with closing(Repository(db)) as repo:
        for name in ("Watch", "Gym"):
            upload(repo, 1, 40, 400, source=name, key=name)
        review, = pending_intervals(repo)
        assert review["reason"] == "suspected_duplicate_workout"
        assert len(review["pending"]) == 2 and "independent" in review["choices"]
        assert not inventory(repo)["workouts"] and readiness(repo)["workouts"]["n"] == 0
        assert latest_visible_source(repo, "workout", NOW) is None
        before = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        choice = "independent" if independent else review["pending"][0]
        resolve_interval(repo, review["token"], choice)
        assert not samples_as_of(repo, before, "workout")
    with closing(Repository(db)) as repo:
        upload(repo, 1, 40, 400, source="Gym", key="Gym")
        assert not list(pending_intervals(repo))
        expected = set(review["pending"]) if independent else {choice}
        assert {r["id"] for r in samples_as_of(repo, NOW, "workout")} == expected
        assert sum(r["n"] for r in inventory(repo)["workouts"].values()) == len(expected)
        assert readiness(repo)["workouts"]["n"] == len(expected)
        assert latest_visible_source(repo, "workout", NOW)["id"] in expected
        for table in ("workout_event", "workout_statistic"):
            assert {r["workout_id"] for r in samples_as_of(repo, NOW, table)} == expected
        assert repo.one("SELECT count(*) FROM workout WHERE record_status='active'")[0] == 2
        upload(repo, 1, 40, 400, source="Third", key="Third")
        with pytest.raises(ValueError, match="stale_workout_interval"):
            resolve_interval(repo, review["token"], choice)
        fresh, = pending_intervals(repo)
        assert len(fresh["pending"]) == 3
        assert not samples_as_of(repo, NOW, "workout")


def test_settings_can_confirm_all_cross_source_workouts(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "sources.db"
    state = workspace.activate(path, create=True)
    with closing(Repository(path)) as repo:
        for name in ("Watch", "Gym"):
            upload(repo, 1, 40, 400, source=name, key=name)
    app = AppTest.from_string(f"""
import streamlit as st
from healthzip.ui.settings_page import _review_intervals
st.session_state.setdefault('activation_id', {state["activation_id"]!r})
st.session_state.setdefault('database_path', {str(path)!r})
_review_intervals()
""", default_timeout=60).run()
    assert not app.exception and len(app.radio) == 1
    assert "全部保留为独立运动" in app.radio[0].options
    app.radio[0].set_value("independent").run()
    app.button[0].click().run()
    assert not app.exception and not app.radio
    with closing(Repository(path)) as repo:
        assert len(samples_as_of(repo, NOW, "workout")) == 2
