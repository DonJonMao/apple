"""Check action text and navigation against the synthetic replay's physical sources.

Run with PYTHONPATH=src:.:tools:tests/training from the checkout:
python tools/monthly_action_audit.py REPLAY_ROOT OUT --jobs 8

Targets the six synthetic batches and the focused cases. The test oracle does
not rate training decisions. For each kind of recommendation it verifies
which exercise, position and visits support it. Execution and safety cases
are also selected directly from their raw records, independently of kind.
Each AppTest uses an isolated SQLite backup. The case path is an output
identifier only. No name, link, fact ID or evidence index defines a source.
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir, closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from traceback import format_exc
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from monthly_fact_replay import summary
from monthly_link_walk import Anchors, _box, visit


def database(folder):
    return folder / (
        "records.db" if (folder / "body.json").is_file() else ".local/healthzip.sqlite3"
    )


def raw_records(folder, destination=None):
    source = database(folder)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if destination:
            with closing(sqlite3.connect(destination)) as backup:
                db.backup(backup)
        (issue,) = db.execute("SELECT report_id,markdown,payload_json FROM joint_period_report")
        assert issue["markdown"].encode() == (folder / "month.md").read_bytes()
        payload = json.loads(issue["payload_json"])
        month = payload["report_month"]
        originals = db.execute(
            """
            SELECT s.*, e.planned_json AS plan, e.position AS exercise_order
            FROM strength_set s
            JOIN training_session_exercise e ON e.id=s.session_exercise_id
            WHERE s.set_type='work' AND s.completion_state='completed' AND s.deleted_at IS NULL
                AND s.set_date LIKE ? ORDER BY s.ended_at, s.session_id, s.set_number
            """,
            (month + "-%",),
        )
        rows = {s["set_uuid"]: dict(s) for s in originals}
    assert len(rows) == len(
        {(r["session_id"], r["exercise_id"], r["set_number"]) for r in rows.values()}
    )
    return rows, issue["report_id"], issue["markdown"], payload["version"]


def load(row):
    basis, value, unit = (row[k] for k in ("load_basis", "load_value", "load_unit"))
    if basis == "bodyweight_no_external":
        return "徒手／无外加负荷"
    if unit == "level":
        prefix = "助力" if basis == "assistance_setting" else ""
        return f"{prefix}第 {float(value):g} 档"
    prefix = {"per_dumbbell_kg": "每只", "external_total_kg": "合计外重", "unknown": ""}[basis]
    return f"{prefix}{float(value):g} {unit}"


def signed_selection(page, option, report, label, row):
    """Verify an actual selection, including the rendered training record and frozen identity."""
    assert not page.exception and not page.error, (page.exception, page.error)
    uid = row["set_uuid"]
    when = (
        datetime.fromisoformat(row["ended_at"])
        .astimezone(ZoneInfo("Asia/Shanghai"))
        .strftime("%Y-%m-%d %H:%M")
    )
    name = f"{row['exercise_name']} · 第 {row['set_number']} 组"
    observed = f"{row['reps']} 次" if row["reps"] is not None else f"{row['duration_s']:g} 秒"
    rev = f"修订 {row['revision']} · {uid[:8]}"
    assert all(t in option for t in (name, when, load(row), observed, rev)), (
        option,
        name,
        when,
        observed,
    )
    text = [item.value for item in page.markdown]
    captions = [item.value for item in page.caption]
    assert label.strip() in [m.strip() for m in text]
    assert f"原组修订 {row['revision']} · {uid}" in captions
    assert f"已完成 · {when} · Asia/Shanghai" in captions
    assert name in text
    assert any(
        f'data-hz-selected-set-ids="{uid}"' in m
        and f'data-hz-selected-report-id="{report}"' in m
        and f'data-hz-selected-session-id="{row["session_id"]}"' in m
        for m in text
    )
    rir = "未填" if row["rir"] is None else f"{row['rir']:g}"
    actual = f"**{load(row)} × {observed} · RIR {rir}**"
    assert actual in text, (actual, text)
    seconds = row["rest_recorded_s"]
    rest = "实际休息未记录" if seconds is None else f"实际休息 {seconds:g} 秒"
    assert any(c.endswith(rest) for c in captions), (rest, captions)
    return dict(
        uid=uid,
        revision=row["revision"],
        option=option,
        actual=actual,
        rest=rest,
        exercise_instance=row["session_exercise_id"],
        condition=row["condition_key"],
    )


def traverse(anchor, report, rows):
    route = urlsplit(anchor["href"])
    params = parse_qs(route.query, strict_parsing=True)
    assert not (route.scheme or route.netloc or route.path)
    assert set(params) == {"workspace", "report", "finding"} and all(
        len(v) == 1 for v in params.values()
    )
    assert params["workspace"] == ["review"] and params["report"] == [report]
    page = visit({k: v[0] for k, v in params.items()})
    seen = []
    options = list(_box(page).options)
    for index, option in enumerate(options):
        if index:
            page = _box(page).select_index(index).run()
        assert options == list(_box(page).options)
        selected = rows[_box(page).value]
        seen.append(signed_selection(page, option, report, anchor["label"], selected))
    assert seen and len(seen) == len({item["uid"] for item in seen})
    return dict(**anchor, default=seen[0]["uid"], selections=seen)


class SignedBrief(Anchors):
    def __init__(self):
        super().__init__()
        self.action = ""

    def handle_data(self, text):
        if self.role == "action":
            self.action += text
        super().handle_data(text)


def capture(folder):
    with TemporaryDirectory() as tmp, chdir(tmp):
        Path(".local").mkdir()
        raw, report, md, version = raw_records(folder, Path(".local/healthzip.sqlite3"))
        entry = visit(dict(workspace="review", report=report))
        (signed,) = [m.value for m in entry.markdown if "data-hz-monthly-first-finding" in m.value]
        parser = SignedBrief()
        parser.feed(signed)
        links = []
        for anchor in parser.links:
            if anchor["role"] == "action":
                assert anchor["label"] in md
                links.append(traverse(anchor, report, raw))
        return dict(
            report=report, version=version, rows=len(raw), links=links, action=parser.action
        )


def capture_worker(args):
    folder, path = args
    owner = sys.modules["__main__"]
    try:
        result = capture(folder)
    except Exception:
        result = dict(error=format_exc())
    finally:
        sys.modules["__main__"] = owner
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return str(path), result.get("error")


def traces(raw):
    tracks = defaultdict(list)
    for row in raw.values():
        tracks[row["exercise_id"], row["set_number"]].append(row)
    return tracks


def target(row):
    return tuple(json.loads(row["plan"]).get("muscle_target_ids", []))


def condition(row):
    return tuple(
        row[k] for k in ("condition_key", "load_basis", "load_value", "load_unit", "equipment")
    )


def output(row):
    return row["duration_s"] if row["reps"] is None else row["reps"]


def difference(chain):
    if len(chain) < 2 or condition(chain[-1]) != condition(chain[-2]):
        return 0
    return output(chain[-1]) - output(chain[-2])


def resting(pair):
    return [(r["rest_recorded_s"], r["rest_recorded_method"]) for r in pair]


def execution_candidates(tracks):
    """Physical, consecutive endpoints and actual RIR samples in the fixture.

    The rest-only fixtures have steady effort. Those with trajectories have
    decimal, unqualified RIR readings. A plateau uses its own run of visits.
    """
    candidates = {}
    for (exercise, slot), chain in tracks.items():
        if len(chain) < 2 or len({condition(r) for r in chain}) != 1:
            continue
        if any(r["pain_flag"] or r["quality_status"] != "acceptable" for r in chain):
            continue
        left, right = chain[-2:]
        rest = resting(chain[-2:])
        changed = len(set(rest)) > 1 and all(seconds is not None for seconds, _ in rest)
        if changed:
            candidates[exercise, slot, "rest_seconds"] = chain[-2:]
        if any(r["rir"] is None or r["rir_qualifier"] for r in chain):
            continue
        increased = output(right) > output(left) and right["rir"] < left["rir"]
        if (changed or increased) and left["rir"] != right["rir"]:
            window = chain
            if output(left) == output(right):
                changes = [i for i, r in enumerate(chain) if output(r) != output(right)]
                if changes:
                    window = chain[changes[-1] + 1 :]
            candidates[exercise, slot, "rir"] = window
    return candidates


def required_execution(tracks, candidates):
    """The replay varies auxiliary movements, changing order and splitting targets.

    Check stable-order single-scope execution scenarios even when an entire
    action and its link are missing. Mixed rep redistribution and simultaneous
    all-slot decline have their own follow-up in this cohort.
    """
    if len({target(c[-1]) for c in tracks.values()}) != 1:
        return False
    if any(len({r["exercise_order"] for r in c}) > 1 for c in tracks.values()):
        return False
    for movement, _, _ in candidates:
        changes = [difference(c) for (k, _), c in tracks.items() if k == movement]
        if min(changes) >= 0 or max(changes) == 0:
            return True
    return False


def identifiers(rows):
    return [r["set_uuid"] for r in rows]


def name(row, parens=False):
    slot = f"第 {row['set_number']} 组"
    return row["exercise_name"] + (f"（{slot}）" if parens else slot)


def execution_details(field, rows):
    first = rows[0]
    prefix = name(first, True) + " · "
    if field == "rest_seconds":
        values, methods = map(list, zip(*resting(rows), strict=True))
        labels = {"manual": "手记", "timer": "计时器", "stopwatch": "秒表"}
        begin, end = map(labels.__getitem__, methods)
        change = (
            begin
            + "休息 "
            + f"{values[0]:g}→"
            + (end if begin != end else "")
            + f"{values[1]:g} 秒"
        )
        return prefix + change + "。", dict(field=field, methods=methods, sequence=values)
    values = [r["rir"] for r in rows]
    detail = "自报余力 " + "→".join(f"{v:g}" for v in values) + " 次"
    if values[-1] < values[-2] and difference(rows) > 0:
        detail += "，次数增加，同时自报余力减少"
    return prefix + detail + "。", dict(field=field, sequence=values)


def task_sources(tracks):
    """Movements are not repeated within the same session in this replay."""
    if all(not c[-1]["started_at"] for c in tracks.values()) and not any(
        target(c[-1]) for c in tracks.values()
    ):
        drops = [r for c in tracks.values() if difference(c) < 0 for r in reversed(c[-2:])]
        if drops:
            return drops
    assert len({k for k, _ in tracks}) == 1
    visits = sorted(
        {r["session_id"]: r["ended_at"] for c in tracks.values() for r in c}.items(),
        key=lambda pair: pair[1],
    )
    changes = [difference(c) for c in tracks.values()]
    specific = min(changes) < 0 < max(changes)
    result = []
    for chain in tracks.values():
        latest = chain[-1]
        if specific and difference(chain) >= 0:
            continue
        result.append(latest)
        if (
            len(chain) > 1
            and chain[-2]["session_id"] == visits[-2][0]
            and condition(chain[-2]) == condition(latest)
        ):
            result.append(chain[-2])
    return result


def rest_pulse(folder, visits):
    """Two whole-movement drops in one scope with a mixed body signal.

    In this fixture only, the sleep-specific check names the first exercise
    when the latest two higher pulse samples are absent from the usable
    protocol. The aligned reminder and the opposed/missing variants differ.
    """
    source = database(folder)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        rates = dict(
            db.execute("""SELECT local_date,normalized_value FROM health_sample
            WHERE canonical_type='resting_heart_rate_bpm' AND record_status='active'""")
        )
    last = [rates.get(r["set_date"]) for r in visits[-2:]]
    prior = [rates.get(r["set_date"]) for r in visits[:-2]]
    return bool(prior) and None not in last + prior and min(last) > max(prior)


def review_sources(folder, tracks):
    """Expected declining slots by observed direction, exercise and target.

    No calculation here consumes the graph, action labels or their links.
    One region uses its consecutive drop. With multiple regions a shared
    movement-pair decline takes precedence, then a whole-exercise decline.
    """
    falling = {k: c for k, c in tracks.items() if difference(c) < 0}
    if not falling:
        rising = [c for c in tracks.values() if difference(c) > 0]
        assert rising, "review has no directional SQL evidence"
        return [r for c in rising for r in reversed(c)]
    whole = {
        k: c for k, c in falling.items() if all(key in falling for key in tracks if key[0] == k[0])
    }
    targets = {target(c[-1]) for c in tracks.values()}
    if len(targets) > 1:
        scopes = defaultdict(set)
        for (exercise, _), c in falling.items():
            scopes[target(c[-1])].add(exercise)
        paired = {k: c for k, c in falling.items() if len(scopes[target(c[-1])]) > 1}
        selected = paired or whole or falling
    elif not next(iter(targets)):
        selected = {k: c for k, c in falling.items() if k not in whole} or falling
    else:
        streak = {k: c for k, c in falling.items() if difference(c[:-1]) < 0}
        selected = streak or falling
        if len({k for k, _ in whole}) > 1 and rest_pulse(folder, next(iter(whole.values()))):
            first = next(iter(whole))[0]
            selected = {k: c for k, c in whole.items() if k[0] == first}
    return [r for c in selected.values() for r in reversed(c)]


def labeled_review(raw, rows, text):
    """Positive wording checks after deriving the members, never a text parser."""
    groups = traces({r["set_uuid"]: r for r in rows})
    exercise_names = list(dict.fromkeys(r["exercise_name"] for r in rows))
    subjects = [chain[0] for chain in groups.values()]
    if len({target(r) for r in raw.values()}) > 1 and all(
        len({r["exercise_order"] for r in c}) > 1 for c in groups.values()
    ):
        assert "原顺序" in text and "新位置" in text, text
    elif all(difference(list(reversed(c))) > 0 for c in groups.values()):
        assert "同条件下的增加" in text, text
    else:
        assert all(n in text for n in exercise_names), text
        exact = "、".join(name(r) for r in subjects)
        grouped = "、".join(name(r, True) for r in subjects)
        compressed = "第 " + "、".join(str(r["set_number"]) for r in subjects) + " 组"
        if "第 " in text:
            assert (
                exact in text
                or grouped in text
                or (len(exercise_names) == 1 and compressed in text)
            ), text
        else:
            assert "回升" in text and "、".join(exercise_names) in text, text
    if "工作组" in text:
        latest = next(r for r in subjects if prior_work(raw, r))
        n = prior_work(raw, latest)
        assert f"上次做到{name(latest, True)}前，已完成 {n} 个工作组。" in text or (
            len(subjects) == 1 and f"上次到这组前已完成 {n} 个工作组。" in text
        ), text


def prior_work(raw, row):
    return sum(
        r["session_id"] == row["session_id"] and r["ended_at"] < row["ended_at"]
        for r in raw.values()
    )


REMINDERS = {
    "先确认下一次安排，不直接沿用历史负荷。下次先记下练前疲劳感受，核对同条件表现。",
    "先确认下一次安排，不直接沿用历史负荷。保持器械、负荷和顺序可比，记下实际休息。",
    "先确认这次使用的器械与负荷，在相同条件下记录实际完成量。",
    "先看练前感受和热身，核对近期安排，并分别记录睡眠和静息心率。",
    "先确认下一次安排，不直接沿用历史负荷。先核对器械、负荷、组位和执行质量，再记录同条件下的实际完成量。",
    "先确认下一次安排，不直接沿用历史负荷。计划允许时按原顺序对照。若沿用新位置，只和新位置比。记录实际顺序和当天感受。",
    "有安排时先确认器械、重量口径，再按组位核对实绩。可点“开始本组”留下实际开始时刻。",
}


def expected_execution(tracks, candidates, parts):
    # The replay puts changed performance ahead of steady slots, preserving
    # physical order within each category. A slot states rest before RIR.
    def steady(key):
        return len({output(r) for r in tracks[key]}) == 1

    ordered = [
        (field, candidates[(*key, field)])
        for key in sorted(tracks, key=steady)
        for field in ("rest_seconds", "rir")
        if (*key, field) in candidates
    ]
    results = []
    effort = False
    for part, (field, rows) in zip(parts[:-1], ordered, strict=True):
        text, values = execution_details(field, rows)
        assert part["text"] == text and part["kind"] == field, (text, part)
        assert part["values"] == values
        effort |= field == "rir" and difference(rows) > 0 and rows[-1]["rir"] < rows[-2]["rir"]
        results.append(identifiers(rows))
    reminder = (
        "下次核对相近努力程度和执行条件下能否保持。" if effort else "下次按相近的执行条件分别核对。"
    )
    assert parts[-1]["kind"] == "reminder" and parts[-1]["text"] == reminder
    return results + [[]]


def expected_actions(folder, raw, parts):
    tracks = traces(raw)
    active = [
        c
        for c in tracks.values()
        if c[-1]["pain_flag"] or c[-1]["quality_status"] == "technique_limited"
    ]
    candidates = execution_candidates(tracks)
    if active:
        assert [p["kind"] for p in parts] == ["safety"]
    elif required_execution(tracks, candidates):
        return expected_execution(tracks, candidates, parts)
    (p,) = parts
    field, text = p["kind"], p["text"]
    if field == "reminder":
        assert text in REMINDERS, text
        return [[]]
    if field == "safety":
        rows = [c[-1] for c in active]
        # Prior normal work is separately identified, never an affected set.
        for track, history in zip(p["tracks"], active, strict=True):
            assert track.get("background", {}).get("refs", []) == identifiers(history[-2:-1])
        assert rows and all(name(c[-1]) in text for c in active), text
    elif field == "task":
        rows = task_sources(tracks)
        assert rows
        if not any(target(r) or r["started_at"] for r in rows) and any(
            difference(c) < 0 for c in tracks.values()
        ):
            assert "回落组" in text and "实际开始" in text, text
        elif len({r["set_number"] for r in rows}) < len(tracks):
            assert rows[0]["exercise_name"] in text, text
            assert f"关注第 {rows[0]['set_number']} 组" in text, text
        else:
            assert rows[0]["exercise_name"] in text, text
            unit = "时长" if rows[0]["duration_s"] is not None else "次数"
            assert any(
                t in text for t in ("看各组" + unit, "先核对原组", "核对相同组位的实际休息")
            ), text
    else:
        assert field == "review", field
        rows = review_sources(folder, tracks)
        labeled_review(raw, rows, text)
    excluded = {r["exercise_name"] for r in raw.values()} - {r["exercise_name"] for r in rows}
    assert not any(n in text for n in excluded), text
    return [identifiers(rows)]


def source_description(r):
    return {
        k: r[k]
        for k in (
            "set_uuid",
            "revision",
            "set_date",
            "ended_at",
            "set_number",
            "session_id",
            "session_exercise_id",
            "exercise_id",
            "exercise_name",
            "condition_key",
            "load_value",
            "load_basis",
            "load_unit",
            "reps",
            "duration_s",
            "rir",
            "rest_recorded_s",
            "rest_recorded_method",
        )
    }


def validate_track(track, raw):
    ids = track["refs"]
    assert ids
    for key, field in (
        ("dates", "set_date"),
        ("instances", "session_exercise_id"),
        ("revisions", "revision"),
    ):
        assert track[key] == [raw[u][field] for u in ids], key
    for u in ids:
        r = raw[u]
        assert track["exercise_id"] == r["exercise_id"] and track["position"] == r["set_number"]
        assert track["target_id"] in (target(r) or (None,))


def verify_bindings(s, md, links, raw, expected):
    parts = s["next_checks"]
    action = s["brief"]["action"]
    doc = s["month_document"]
    assert "".join(p["text"] for p in parts) == action
    assert md.split("## 下一步\n\n")[1].splitlines()[0] == action
    selected = []
    for part, entry, ids in zip(parts, doc["layout"]["action"], expected, strict=True):
        assert part["text"] == entry["text"]
        assert [u for t in part["tracks"] for u in t["refs"]] == ids
        if not ids:
            assert not entry["fact_id"] and part["kind"] == "reminder"
            continue
        for t in part["tracks"]:
            validate_track(t, raw)
        fact = doc["facts"][entry["fact_id"]]
        assert fact["kind"] == "check" and fact["role"] == "action"
        assert fact["refs"] == ids and fact.get("values") == part.get("values")
        assert fact["subjects"] == sorted({raw[u]["exercise_id"] for u in ids})
        assert fact["sources"] == dict(kind=part["kind"], tracks=part["tracks"])
        selected.append((part, ids))
    claims = [c for c in s["brief_claims"] if c["role"] == "action"]
    indices = []
    for (part, ids), claim, link in zip(selected, claims, links, strict=True):
        assert link["label"] == part["text"] == claim["text"]
        assert link["default"] == ids[0] and [a["uid"] for a in link["selections"]] == ids
        for u, option in zip(ids, link["selections"], strict=True):
            assert option["revision"] == raw[u]["revision"]
            assert option["exercise_instance"] == raw[u]["session_exercise_id"]
            assert option["condition"] == raw[u]["condition_key"]
        for i, track in zip(claim["evidence"], part["tracks"], strict=True):
            assert type(i) is int and 0 <= i < len(s["evidence"])
            item = s["evidence"][i]
            assert item["role"] == "action" and item["text"] == link["label"]
            assert item["refs"] == track["refs"] and item["target_id"] == track["target_id"]
            assert item["series_id"] == track["series_id"]
            indices.append(i)
    assert len(indices) == len(set(indices)) and indices == s["brief_links"]["action"]
    assert s["overview"]["action_refs"] == list(dict.fromkeys(u for ids in expected for u in ids))


def historical(raw, action, links):
    """Old grouped links lack typed actions. Only compare old stated changes.

    Retain the old page and every record as observed, including the first
    choice. This scan cannot certify other historical recommendations.
    """
    if " · 手记休息 " not in action:
        return dict(status="not_scanned")
    candidates = execution_candidates(traces(raw))
    required = []
    for (_, _, field), rows in candidates.items():
        label, values = execution_details(field, rows)
        quantity = label.partition(" · ")[2].removesuffix("。")
        assert name(rows[0], True) in action and quantity in action
        required.append(dict(field=field, values=values, ids=identifiers(rows)))
    assert required
    actual = [v["uid"] for link in links for v in link["selections"]]
    union = list(dict.fromkeys(u for item in required for u in item["ids"]))
    missing = [u for u in union if u not in actual]
    extra = [u for u in actual if u not in union]
    return dict(
        status="mismatch" if missing or extra else "covered_only",
        expected=required,
        actual=actual,
        missing=missing,
        extra=extra,
    )


def physical(row):
    return {k: v for k, v in row.items() if k not in {"set_uuid", "session_exercise_id"}}


def compare_runs(previous, current):
    # Data generated in two databases receives different UUIDs. Use the full
    # physical training sequence and per-action field trajectories instead.
    assert previous["training_digest"] == current["training_digest"]
    assert previous["report"] != current["report"] and previous["version"] != current["version"]
    if previous["status"] != "mismatch":
        return

    def changes(case):
        sql = {r["set_uuid"]: physical(r) for r in case["raw_sql"]}
        return Counter(
            (e["field"], json.dumps([sql[u] for u in e["ids"]], sort_keys=True))
            for e in case["expected"]
            if e["ids"]
        )

    assert changes(previous) == changes(current)
    current["corrected_from"] = previous["report"]


def audit_case(folder, path, baseline):
    raw, report, md, version = raw_records(folder)
    observed = json.loads(path.read_text())
    assert "error" not in observed, observed.get("error")
    assert (
        observed["report"] == report
        and observed["version"] == version
        and observed["rows"] == len(raw)
    )
    links = observed["links"]
    s = summary(folder)
    action = s["brief"]["action"]
    result = dict(
        report=report, version=version, training_sets=len(raw), action=action, links=links
    )
    signature = [physical(source_description(r)) for r in raw.values()]
    result["training_digest"] = sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    if baseline:
        result.update(historical(raw, action, links))
    elif observed["action"] != action:
        raise ValueError("signed action differs from summary")
    else:
        parts = s["next_checks"]
        assert parts and action.strip()
        expected = expected_actions(folder, raw, parts)
        verify_bindings(s, md, links, raw, expected)
        result.update(
            status="concrete" if links else ("generic" if raw else "no_data"),
            expected=[
                dict(field=p["kind"], text=p["text"], ids=ids, values=p.get("values"))
                for p, ids in zip(parts, expected, strict=True)
            ],
        )
    sources = {u for item in result.get("expected", []) for u in item["ids"]}
    sources.update(result.get("actual", []))
    result["raw_sql"] = [source_description(r) for u, r in raw.items() if u in sources]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Synthetic monthly replay root")
    parser.add_argument("out", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument(
        "--reuse", action="store_true", help="Recheck previously saved AppTest receipts"
    )
    parser.add_argument(
        "--baseline", action="store_true", help="Measure old grouped rest links only"
    )
    parser.add_argument(
        "--before",
        type=Path,
        help="Also compare training input and stated execution traces with a baseline audit.json",
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions must be enabled")
    root, out = args.root.resolve(), args.out.resolve()
    tasks = [
        (f.parent, out / f.parent.relative_to(root) / "observed.json")
        for f in sorted(root.rglob("month.md"))
    ]
    if not tasks:
        parser.error("no generated month.md found")
    before = json.loads(args.before.read_text())["cases"] if args.before else {}
    if args.before:
        if args.baseline or set(before) != {str(case.relative_to(root)) for case, _ in tasks}:
            parser.error("expected one revised replay for each baseline case")
        if any(b["status"] == "unverified" for b in before.values()):
            parser.error("baseline receipts incomplete")
    out.mkdir(parents=True, exist_ok=True)
    if not args.reuse:
        with ProcessPoolExecutor(args.jobs) as pool:
            for path, error in pool.map(capture_worker, tasks):
                if error:
                    print(path, error, file=sys.stderr)
    results = {}
    for case, path in tasks:
        key = str(case.relative_to(root))
        try:
            results[key] = audit_case(case, path, args.baseline)
            if args.before:
                compare_runs(before[key], results[key])
        except Exception:
            results[key] = dict(status="unverified", error=format_exc())
            print(key, results[key]["error"], file=sys.stderr)
    links = [link for item in results.values() for link in item.get("links", [])]
    counts = Counter(r["status"] for r in results.values())
    fields = Counter(e["field"] for r in results.values() for e in r.get("expected", []))
    totals = dict(
        reports=len(tasks),
        by_status={k: counts[k] for k in sorted(set(counts) | {"unverified", "no_data"})},
        expected_items=dict(fields),
        links=len(links),
        options=sum(len(link["selections"]) for link in links),
    )
    if not args.baseline:
        totals["missing_items"] = sum(n for k, n in fields.items() if k != "reminder") - len(links)
    if args.before:
        totals["training_inputs_matched"] = len(results) - counts["unverified"]
        totals["previous_mismatches_verified"] = sum(
            "corrected_from" in r for r in results.values()
        )
    (out / "audit.json").write_text(
        json.dumps(dict(summary=totals, cases=results), ensure_ascii=False, indent=2)
    )
    print(json.dumps(totals, ensure_ascii=False))
    return int(bool(counts["unverified"] or counts["mismatch"] or totals.get("missing_items")))


if __name__ == "__main__":
    raise SystemExit(main())
