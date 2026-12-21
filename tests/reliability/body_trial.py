"""Synthetic body and report trials. Run with python -m tests.reliability.body_trial."""
import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, reconstruct_report

from .body_book import (
    BASIS,
    BOUNDARIES,
    DEVICE,
    EDGES,
    LIFT,
    WEIGHT,
    Book,
    at,
    check_document,
    check_edges,
    check_nights,
    check_prior,
    check_run,
    delayed_samples,
    expected_edges,
    key,
    night,
    sleep_schedule,
)


def log(**event):
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)


class Clock(datetime):
    """Only process-local clock reads change. Transactions, triggers and commits are real."""
    instant = at(9, 1)

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz) if tz else cls.instant.astimezone().replace(tzinfo=None)

    @classmethod
    def advance(cls, instant=None):
        stamp = instant or cls.instant + timedelta(seconds=1)
        assert stamp >= cls.instant
        cls.instant = stamp
        return stamp


@contextmanager
def controlled(directory, *, existing=False):
    Clock.instant = at(9, 1)
    with (
        patch("healthzip.db.publication._clock", lambda: Clock.now(UTC).isoformat()),
        patch("healthzip.db.repository.datetime", Clock),
        patch("healthzip.importers.incremental.datetime", Clock),
        patch("healthzip.training.semantics.datetime", Clock),
        patch("healthzip.workflows.period_report.datetime", Clock),
    ):
        @contextmanager
        def reopen():
            with closing(Repository(directory / "body.db")) as repo, closing(sqlite3.connect(":memory:")) as delegate:
                def strftime(fmt, value):
                    if value == "now":
                        value = Clock.now(UTC).isoformat()
                    return delegate.execute("SELECT strftime(?,?)", (fmt, value)).fetchone()[0]

                repo.conn.create_function("strftime", 2, strftime)
                yield repo

        if not existing:
            with reopen() as repo:
                TrainingService(repo).create_equipment("合成器械", "smith", equipment_id=DEVICE)
        yield reopen


def train(reopen, book, start, reps, *, backfill=False, targeted=True):
    rows = book.session(start, reps)
    goals = {"muscle_target_ids": ["muscle.pectoralis_major"]}
    targets = {
        **goals,
        "outcome_selections": [dict(domain_id="local_muscular_endurance", revision="1",
                                    target_source="user_explicit", effective_from=at(9, 1, 0).isoformat(), priority=1)],
        "sets": [dict(load_value=int(WEIGHT), load_unit="kg", load_basis=BASIS, reps_min=6, reps_max=11)],
    }
    condition = dict(equipment_instance_id=DEVICE, load_basis=BASIS, load_basis_confirmed=True,
                     side="both", repetition_semantics="simultaneous", rom_protocol="full",
                     reference_protocol=dict(protocol_id="standard", version="1",
                                             reference_policy_id="first_work_set", effort_protocol="self_reported_RIR",
                                             tempo="controlled", rest_protocol="180s"),
                     settings={"bench": 30}, settings_confirmed=True)
    Clock.advance(None if backfill else start)
    with reopen() as repo:
        svc = TrainingService(repo)
        session = svc.start_session("合成胸", session_goals=goals if targeted else None, started_at=start.isoformat())
        Clock.advance()
        instance = svc.add_exercise(session["id"], LIFT, condition, targets=targets if targeted else None,
                                    populate_sets=False)
        for row in rows:
            end = row.start + timedelta(seconds=30)
            Clock.advance(None if backfill else end + timedelta(seconds=1))
            actual = dict(completion_state="completed", set_type="work", load_value=int(WEIGHT), load_unit="kg",
                          reps=row.reps, rir=2, quality_status="acceptable", pain_flag=False,
                          started_at=row.start.isoformat(), ended_at=end.isoformat())
            written = svc.add_set(instance["id"], set_id=row.uid, actual=actual)
            assert written["set_uuid"] == row.uid and written["revision"] == row.revision
        end = start + timedelta(minutes=20)
        Clock.advance(None if backfill else end)
        svc.end_session(session["id"], ended_at=end.isoformat())
    log(train=start, recorded=Clock.instant, reps=reps, groups=[row.uid for row in rows])


def packet(sample):
    start, end = sample.start.isoformat(), sample.end.isoformat()
    row = dict(id=sample.name, start=start, end=end, sourceName="合成手表", sourceVersion="1.0", device="sim",
               event_time_precision=sample.precision)
    if sample.bpm is not None:
        return dict(row, type="HKQuantityTypeIdentifierRestingHeartRate", value=sample.bpm, unit="count/min",
                    protocol_id="rhr-v1")
    return dict(row, type="HKCategoryTypeIdentifierSleepAnalysis", value="HKCategoryValueSleepAnalysisAsleep",
                protocol_id="watch-v1", sleep_episode=dict(id="episode-" + sample.name, start=start, end=end,
                                                          classification="main", complete=True,
                                                          origin="source_session", declared_at=end))


def receive(reopen, book, samples, stamp):
    Clock.advance(stamp)
    book.receive(samples, stamp)
    with reopen() as repo:
        receipt = import_json_payload({"samples": [packet(item) for item in samples]}, repo,
                                      source_name="simulator", source_kind="canonical")
        assert receipt.new == len(samples), receipt
    log(received=stamp, names=[item.name for item in samples])


def check_current(reopen, book):
    with reopen() as repo:
        svc = TrainingService(repo)
        count = repo.one("SELECT count(*) FROM strength_set")[0]
        assert count == len(book.history)
        for uid, history in book.history.items():
            saved = svc.get_set(uid)
            row = history[-1]
            assert (saved["reps"], saved["revision"], bool(saved["deleted_at"])) == (
                row.reps, row.revision, row.deleted), (uid, history, saved)


def check_inputs(repo, report, expected):
    stamp, groups, samples = expected
    assert datetime.fromisoformat(report["cutoff_time"]) == stamp
    multi = report["multi_period"]
    actual = multi["raw_training_records"]
    by_uid = {row["set_uuid"]: row for row in actual}
    assert len(actual) == len(groups) and by_uid.keys() == groups.keys(), (by_uid.keys(), groups.keys())
    for uid, row in groups.items():
        got = by_uid[uid]
        assert (got["reps"], got["revision"], got["rir"], got["pain_flag"]) == (row.reps, row.revision, 2, False)
        assert datetime.fromisoformat(got["session_started_at"]) == row.session
        assert datetime.fromisoformat(got["started_at"]) == row.start
        assert got["catalog_id"] == LIFT and got["condition"]["equipment_instance_id"] == DEVICE
        assert got["condition"]["load_basis"] == BASIS and got["condition"]["side"] == "both"
        assert Decimal(str(got["load_value"])) == WEIGHT and got["load_unit"] == "kg"

    # Database IDs are opaque. Bind each one to its sample using the durable source ledger,
    # independently of report output. These samples have exactly one revision each.
    durable = {}
    for record in repo.rows("""SELECT record_id,revision_id,payload_json FROM source_revision
                               WHERE table_name='health_sample'"""):
        name = json.loads(record["payload_json"])["source_record_id"].removeprefix("simulator:")
        assert name not in durable
        durable[name] = ("health_sample:" + str(record["record_id"]), record["revision_id"])
    rows = multi["raw_body_records"]
    assert len(rows) == len(samples) == len({r["id"] for r in rows})
    assert {durable[k][0]: durable[k][1] for k in samples} == multi["body_source_revisions"]
    for row in rows:
        name = row["source_record_id"].removeprefix("simulator:")
        sample, available = samples[name]
        assert row["id"] == durable[name][0] and datetime.fromisoformat(row["available_at"]) == available, (
            row["id"], available, row["available_at"])
        assert datetime.fromisoformat(row["start_utc"]) == sample.start
        assert datetime.fromisoformat(row["end_utc"]) == sample.end
        assert row["source_name"] == "合成手表" and row["device"] == "sim"
        assert row["raw_value"] == str(packet(sample)["value"])
        assert row["raw_unit"] == packet(sample).get("unit")
        metadata = json.loads(row["metadata_json"])
        assert metadata["event_time_precision"] == sample.precision
        assert metadata["original_timestamps"]["start"] == sample.start.isoformat()
    log(request=report["freeze_request_id"], cutoff=stamp, sets=len(groups), samples=len(samples),
        sequence=report["publication_snapshot"], revisions={k: r.revision for k, r in groups.items() if r.revision > 1},
        body_ids={k: durable[k] for k in samples})
    return durable


def sign(repo, request, cutoff, month="2026-11", *, zone="Asia/Shanghai", **options):
    return create_report(repo, {"cutoff_time": cutoff.isoformat(), "timezone": zone},
                         period="month", report_month=month, knowledge_root=repo.path.parent / "missing",
                         request_id=request, include_details=True, **options)


def reopen_reports(reopen, originals, modes=None):
    for old in originals:
        with reopen() as repo:
            rid, request = old["report_id"], old["freeze_request_id"]
            stamp = datetime.fromisoformat(old["cutoff_time"])
            bundle = json.loads(json.dumps(audit_bundle(repo, rid), sort_keys=True))
            same = sign(repo, request, stamp, old["report_month"], **(modes or {}).get(request, {}))
            for doc in (same, load_report(repo, rid, include_details=True), reconstruct_report(bundle)):
                assert doc == old and doc["markdown"].encode() == old["markdown"].encode()
            check_document(old["markdown"].encode(), same["markdown"].encode())
            if request == "original":
                alarm("10-download-byte", check_document, old["markdown"].encode(), b"?" + same["markdown"].encode()[1:])
            log(reopened=request, report=rid, audit=True, replay=True,
                markdown_sha256=sha256(old["markdown"].encode()).hexdigest())


def delayed(reopen):
    book, originals = Book(), []

    def issue(request, frozen=None):
        expected = book.issues[frozen] if frozen else book.freeze(request, Clock.advance())
        Clock.advance()
        with reopen() as repo:
            # Keep one formal archive and deliberately request custom analyses
            # of the historical input cuts for the remaining comparisons.
            options = {} if request == "original" else {"display_count": 5}
            doc = sign(repo, request, expected[0], **options)
            if originals:
                assert doc["archive_kind"] == "custom"
                assert load_report(repo, originals[0]["report_id"])["markdown"] == originals[0]["markdown"]
            check_inputs(repo, doc, expected)
            pairs = doc["multi_period"]["sleep_strength"]["value"]["groups"]
            for series in pairs:
                assert not series["adjacent_changes"]
                for row in series["rows"]:
                    assert row["known_before_training"] is False and row["review_only"] is True
                    assert row["sleep_24h_known_minutes"] is None
            assert not any(r["role"] == "body" for r in doc["multi_period"]["observation_summary"]["evidence"])
            originals.append(doc)

    Clock.advance(at(12, 9))
    for i, d in enumerate((1, 8, 15, 22, 29)):
        train(reopen, book, at(11, d), 7 + i, backfill=True, targeted=False)
        check_current(reopen, book)
    issue("original")
    items = delayed_samples()
    assert len(items) == 106 and sum(sample.bpm is not None for sample in items) == 45
    receive(reopen, book, items, at(12, 10))
    book.freeze("synchronized", Clock.advance())
    victim, following, last = key(at(11, 15), 2), key(at(11, 15), 3), key(at(11, 29), 3)
    for i in range(21):
        value = 6 + i % 8
        base = book.change(last, reps=value)
        Clock.advance()
        with reopen() as repo:
            TrainingService(repo).edit_set(last, {"reps": value}, base_revision=base)
        check_current(reopen, book)
        log(correction=i + 1, value=value, revision=base + 1)
        if i == 9:
            book.freeze("tenth", Clock.advance())
    base = book.change(victim, deleted=True)
    book.change(following)
    Clock.advance()
    with reopen() as repo:
        deleted = TrainingService(repo).delete_set(victim, base_revision=base)
    check_current(reopen, book)
    issue("deleted")
    base = book.change(victim, deleted=False)
    book.change(following)
    Clock.advance()
    with reopen() as repo:
        TrainingService(repo).undo_event(deleted["event_id"], base_revision=base)
    check_current(reopen, book)
    issue("restored")
    for name in ("original", "synchronized", "tenth"):
        issue("again-" + name, name)
    reopen_reports(reopen, originals, {doc["freeze_request_id"]: {"display_count": 5} for doc in originals[1:]})
    log(trial="delayed", reports=len(originals), historical=3, corrections=21, sleep=61, heart=45, passed=True)



def alarm(name, check, *args):
    """Corrupt only adapter results. Require each independent comparison to detect the error."""
    try:
        check(*args)
    except AssertionError:
        log(mutation=name, detected=True)
    else:
        raise AssertionError(f"undetected: {name}")


def endpoints(multi, durable):
    summary = multi["observation_summary"]
    sample = summary["body_review"]["sample"]
    assert sample == dict(comparisons=2, nights=6, position_pairs=6, sessions=10)
    body = [r for r in summary["evidence"] if r["role"] == "body"]
    log(sample=sample, evidence=body, text=summary["brief"]["body"])
    assert "反例" in summary["brief"]["body"]
    by_ref = {ref: (name, version) for name, (ref, version) in durable.items()}
    raw = {r["id"]: r for r in multi["raw_body_records"]}
    edges, joint = {}, []
    for pair in body:
        edge = pair["metric"], tuple(pair["refs"])
        assert edge not in edges
        edges[edge] = []
        for i in (0, 1):
            ref, = pair["body_refs"][i]
            name, version = by_ref[ref]
            revision, = pair["body_revisions"][i]
            if pair["metric"] == "main_sleep_minutes":
                assert pair["relation"] == "counterexample"
                assert revision["record_ref"] == ref and revision["source_record_id"] == "simulator:" + name
                encoded = json.dumps(raw[ref], sort_keys=True, ensure_ascii=False).encode()
                assert revision["revision_sha256"] == sha256(encoded).hexdigest()
            else:
                assert revision == version
            edges[edge].append((pair["revisions"][i], pair["outcome_values"][i], name, 1, pair["body_values"][i],
                                datetime.fromisoformat(pair["available_at"][i])))
    for link in summary["body_review"]["joint_pairs"]:
        sleep, pulse = (summary["evidence"][link[k]] for k in ("sleep", "pulse"))
        assert sleep["refs"] == pulse["refs"]
        joint.append(tuple(sleep["refs"]))
    check_edges(edges, joint)
    cross = deepcopy(edges)
    before, after = expected_edges([(8, 11), (17, 20)], 1)
    row = cross["resting_heart_rate_bpm", before]
    wrong_day = cross["resting_heart_rate_bpm", after][0][2]
    row[0] = (*row[0][:2], wrong_day, *row[0][3:])
    alarm("8-other-date-pulse", check_edges, cross, joint)
    crossed = dict(edges)
    crossed["resting_heart_rate_bpm", (before[0], after[1])] = crossed.pop(("resting_heart_rate_bpm", before))
    alarm("8-skipped-endpoint", check_edges, crossed, joint)


def check_sleep(multi, durable):
    metric = multi["sleep_strength"]
    values = {row["set_uuid"]: row["reps"] for row in multi["raw_training_records"]}
    assert (metric["valid_n"], metric["total_n"], metric["n_sessions"]) == (21, 30, 10)
    assert len(metric["value"]["groups"]) == 3
    observed = {}
    for group in metric["value"]["groups"]:
        position = group["position"]
        log(position=position, rows=[(r["date"], r["reps"], r["sleep_minutes"], r["known_before_training"])
                                    for r in group["rows"]], excluded=group["exclusions"])
        assert group["candidate_session_count"] == len(BOUNDARIES) and group["paired_session_count"] == 7
        pairs = [(r["previous_record_refs"][0], r["record_refs"][0]) for r in group["adjacent_changes"]]
        assert pairs == expected_edges(EDGES, position)
        assert [r["date"] for r in group["counterexamples"]] == ["2026-11-05"]
        assert [r["date"] for r in group["support"]] == ["2026-11-20"]
        assert group["groups"]["shorter"]["reps"] == [12, 6] and group["limitations"]
        excluded = {r["date"]: r["record_refs"][0] for r in group["exclusions"]}
        assert excluded == {str(at(11, day).date()): key(at(11, day), position) for day in (11, 23, 29)}
        assert any("precision_unknown" in r["reason"] and r["date"] == "2026-11-29" for r in group["exclusions"])
        for row in group["rows"]:
            uid, = row["record_refs"]
            assert uid not in observed and row["revision"] == 1
            assert row["sleep_source_record_ids"] == [durable["night-" + row["date"]][0]]
            if row["date"] == "2026-11-02":
                assert row["reference"]["recorded_days"] == 28 and row["reference"]["value"] == 420
            if row["date"] == "2026-11-14":
                assert datetime.fromisoformat(row["sleep_available_at"]) == at(11, 14)
                assert datetime.fromisoformat(row["sleep_end"]) == at(11, 14)
            known = row["known_before_training"]
            assert row["review_only"] is (not known)
            assert row["sleep_24h_known_minutes"] == (row["sleep_minutes"] if known else None)
            assert row["sleep_24h_observed_minutes"] == row["sleep_minutes"]
            observed[uid] = (row["sleep_minutes"], known, row["reps"])
        for row in group["comparable_training_sessions"]:
            uid, = row["record_refs"]
            if uid not in observed:
                assert uid in excluded.values()
                observed[uid] = (None, None, values[uid])
    check_nights(observed)
    false_zero = dict(observed)
    false_zero[key(at(11, 23), 1)] = (0, None, 7)
    alarm("7-missing-sleep-as-zero", check_nights, false_zero)
    false_known = dict(observed)
    false_known[key(at(11, 17), 2)] = (300, True, 11)
    alarm("9-backdated-night", check_nights, false_known)


def boundaries(reopen):
    book = Book()
    for stamp, event in sleep_schedule():
        if isinstance(event, int):
            train(reopen, book, stamp, event)
        else:
            receive(reopen, book, event, stamp)
    expected = book.freeze("endpoints", Clock.advance(at(12, 1, 1)))
    Clock.advance()
    with reopen() as repo:
        doc = sign(repo, "endpoints", expected[0])
        durable = check_inputs(repo, doc, expected)
        multi = doc["multi_period"]
        endpoints(multi, durable)
        check_sleep(multi, durable)
    reopen_reports(reopen, [doc])
    log(trial="boundaries", passed=True)



def running(reopen, stamp, version, minutes):
    Clock.advance(stamp)
    tree = Element("HealthData")
    start = at(11, 1, 21)
    end = start + timedelta(minutes=minutes)
    fmt = "%Y-%m-%d %H:%M:%S %z"
    event = SubElement(tree, "Workout", workoutActivityType="HKWorkoutActivityTypeRunning",
                       device="watch", sourceName="合成手表", totalDistance="5", totalDistanceUnit="km",
                       startDate=start.strftime(fmt), endDate=end.strftime(fmt),
                       duration=str(minutes), durationUnit="min")
    for label, value in [("Identifier", "run-1"), ("Version", str(version))]:
        SubElement(event, "MetadataEntry", key="HKMetadataKeySync" + label, value=value)
    with reopen() as repo:
        path = repo.path.with_suffix(".zip")
        with ZipFile(path, "w") as out:
            out.writestr("apple_health_export/export.xml", tostring(tree))
        result = import_apple_zip(path, repo)
        log(running=stamp, duration=minutes, version=version, result=result.as_dict())
        assert result.status == "completed"


def restore_conflict(reopen, book):
    uid = key(at(10, 29), 2)
    Clock.advance(at(12, 4))
    base = book.change(uid, reps=6)
    with reopen() as repo:
        TrainingService(repo).edit_set(uid, {"reps": 6}, base_revision=base)
    Clock.advance()
    with reopen() as repo:
        proposal = TrainingService(repo).edit_set(uid, {"reps": 11}, base_revision=base)
    check_current(reopen, book)
    Clock.advance()
    with reopen() as repo:
        svc = TrainingService(repo)
        conflict, = svc.list_conflicts()
        assert conflict["id"] == proposal["conflict_id"] and conflict["entity_id"] == uid
        assert (conflict["current"]["reps"], conflict["proposed"]["reps"]) == (6, 11)
        log(conflict=conflict["id"], uid=uid, before=6, proposed=11, revision=2)
        base = book.change(uid, reps=11)
        svc.resolve_conflict(proposal["conflict_id"], choice="apply_proposed", expected_revision=base)
    check_current(reopen, book)
    with reopen() as repo:
        assert not TrainingService(repo).list_conflicts()
    log(recovered=uid, revision=3, reps=11)


def inspect_month(repo, doc, expected, minutes, stage):
    check_inputs(repo, doc, expected)
    activity = read_report_day(repo, doc, "2026-11-01")
    assert activity["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
    observed = [(datetime.fromisoformat(r["start_utc"]), datetime.fromisoformat(r["end_utc"]), r["duration_seconds"])
                for r in activity["activities"]]
    check_run(observed, minutes)
    if doc["freeze_request_id"] == "november":
        alarm("10-duplicate-workout", check_run, observed * 2, minutes)
    summary = doc["multi_period"]["observation_summary"]
    assert not doc["multi_period"]["coverage"]["conflicted_set_refs"]
    if minutes == 45:
        late = [r for r in summary["records"] if r.get("retrospective_sleep")]
        assert {r["id"] for r in late} == {key(at(11, 2), p) for p in (1, 2, 3)}
        assert all(not r["sleep"] and r["retrospective_sleep"]["known_before_training"] is False for r in late)
    seen = {}
    for action in summary["actions"]:
        prior = action["prior_observation"]
        ref = prior["baseline"]["id"]
        points = action.get("followup", {}).get("points", [])
        values = [(r["id"], r["revision"], r["value"]) for r in points if r["date"].startswith("2026-11")]
        origin = "october-stage" if prior["source_id"] == stage["report_id"] else prior["source_id"]
        assert ref not in seen
        seen[ref] = (origin, action["status"], values)
    log(issue=doc["freeze_request_id"], prior=seen, workouts=observed)
    check_prior(seen)
    if doc["freeze_request_id"] == "november":
        replaced = dict(seen)
        uid = next(iter(replaced))
        replaced[uid] = ("october-late", *replaced[uid][1:])
        alarm("9-late-prior", check_prior, replaced)


def calendar(reopen):
    book = Book()
    for i, d in enumerate((2, 9, 16, 23)):
        train(reopen, book, at(10, d), 7 + i)
    early = book.freeze("october-stage", at(10, 24, 10))
    Clock.advance(at(10, 24, 12))
    with reopen() as repo:
        stage = sign(repo, "october-stage", early[0], "2026-10")
        check_inputs(repo, stage, early)
        assert datetime.fromisoformat(stage["created_at"]) == at(10, 24, 12)
    train(reopen, book, at(10, 29), 11)
    october = book.freeze("october-late", at(11, 1, 1))
    running(reopen, at(11, 1, 22), 1, 50)
    for i, d in enumerate((2, 9, 16, 23)):
        train(reopen, book, at(11, d), 12 + i)
    original = book.freeze("november", at(12, 1, 1))
    Clock.advance(at(12, 1, 2))
    with reopen() as repo:
        first = sign(repo, "november", original[0])
        inspect_month(repo, first, original, 50, stage)
    running(reopen, at(12, 2), 2, 45)
    receive(reopen, book, [night(at(11, 2, 7), 390)], at(12, 3))
    restore_conflict(reopen, book)
    Clock.advance(at(12, 5))
    with reopen() as repo:
        late = sign(repo, "october-late", october[0], "2026-10")
        check_inputs(repo, late, october)
    Clock.advance(at(12, 6))
    with reopen() as repo:
        strict = sign(repo, "strict-again", original[0], mode="strict")
        inspect_month(repo, strict, original, 50, stage)
        assert first["publication_snapshot"] == strict["publication_snapshot"]
        assert first["fact_evidence"] == strict["fact_evidence"]
        assert late["report_id"] not in json.dumps(strict["multi_period"]["observation_summary"]["actions"])
        Clock.advance()
        progress = []
        cached = sign(repo, "strict-cache", original[0], mode="strict", progress=progress.append)
        log(cache=progress)
        assert not progress
        assert first == strict == cached
        inspect_month(repo, cached, original, 50, stage)
    today = book.freeze("today", Clock.advance(at(12, 18)))
    Clock.advance()
    with reopen() as repo:
        review = sign(repo, "today", today[0], mode="retrospective")
        inspect_month(repo, review, today, 45, stage)
        basis = review["history_basis"]["issues"][late["report_id"]]
        assert late["report_id"] in review["markdown"] and basis["published_at"] in review["markdown"]
        assert basis["created_at"] == late["created_at"] and "回顾" in review["markdown"]
        try:
            sign(repo, "today", today[0], mode="strict")
        except ValueError as exc:
            log(mode_rejected=str(exc))
        else:
            raise AssertionError("one request must not switch modes")
    reopen_reports(reopen, [stage, first, late, strict, cached, review], {
        "strict-again": dict(mode="strict"), "strict-cache": dict(mode="strict"), "today": dict(mode="retrospective")})
    log(trial="calendar", combination=5, months=4, reports=4, requests=6, followups=12, passed=True)


if __name__ == "__main__":
    options = {"delayed": delayed, "boundaries": boundaries, "calendar": calendar}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", choices=options)
    with TemporaryDirectory() as folder, controlled(Path(folder)) as connect:
        options[parser.parse_args().trial](connect)
