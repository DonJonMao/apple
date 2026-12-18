"""Check the five synthetic sleep controls from replay_focus.py against raw SQL in Chromium.

Pass the replay root, not a copy of the app's working directory. The --archive
option is for replay_focus.py outputs signed before the body-range correction.
"""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import monthly_report_v3_browser as web
from monthly_body_navigation import check_width, choose, graph_pair
from playwright.sync_api import expect, sync_playwright
from report_navigation_429r import click
from strength_workbench_browser_check import isolated_app

CASES = {
    "gap_level2": ("11/07→11/11", "11/11→11/15", "11/15→11/19", "11/19→11/23", "2 次实绩持平"),
    "abfull": ("自报余力", "3→1→2→2", "第 2、3 组实际休息", "180→360→180→180"),
    "abmissing": ("11/03→11/07", "自报余力", "3→1 次", "第 2、3 组实际休息", "180→360 秒"),
    "ab2miss": ("11/03→11/07", "420→390 分钟", "10→9 次"),
    "newweightback": ("11/03→11/07", "11/15", "回到", "60 kg", "65 kg", "不能跨"),
}


def sleep(row):
    payload = json.loads(row["payload_json"])
    assert payload["canonical_type"] == "sleep_stage" and payload["device"] == "synthetic-watch"
    start, stop = [datetime.fromisoformat(payload[k]) for k in ("start_utc", "end_utc")]
    ref = f"health_sample:{row['record_id']}"
    version = dict(
        payload,
        id=ref,
        record_kind="health_sample",
        available_at=row["available_at"],
        temporal_provenance=row["temporal_provenance"],
        event_start=payload["start_utc"],
        event_end=payload["end_utc"],
    )
    sha = hashlib.sha256(
        json.dumps(version, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return dict(minutes=int((stop - start).total_seconds() // 60), source=ref, digest=sha)


def expectations(source, db, archive):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rid, encoded, md = conn.execute(
            "SELECT report_id,payload_json,markdown FROM joint_period_report"
        ).fetchone()
        expected = "4.30.0" if archive else "4.30.1"
        assert json.loads(encoded)["version"] == "joint-period-report-" + expected
        assert (source / "month.md").read_bytes() == md.encode()
        nights = {
            r["available_at"][:10]: sleep(r)
            for r in conn.execute("SELECT * FROM source_revision WHERE table_name='health_sample'")
        }
        rows = [
            dict(r, **nights.get(r["set_date"], {}))
            for r in conn.execute(
                "SELECT * FROM strength_set WHERE set_type='work' AND completion_state='completed' "
                "AND deleted_at IS NULL ORDER BY ended_at"
            )
        ]
    visits = json.loads((source / "input.json").read_text())["history"]
    assert len(rows) == len(visits) * 3
    for i, row in enumerate(rows):
        visit = visits[i // 3]
        (exercise,) = visit["acts"]
        assert row["set_date"] == visit["day"] and row.get("minutes") == visit.get("sleep")
        assert row["set_number"] == i % 3 + 1 and row["reps"] == exercise["reps"][i % 3]
        assert row["exercise_id"] == exercise["ex"] and float(row["load_value"]) == exercise["load"]
        assert row["rir"] == exercise.get("rir", 2)
        assert row["rest_recorded_s"] == (exercise.get("rest", 180) if i % 3 else None)
    # These five controlled inputs have the same equipment and service protocol
    # throughout. Match only immediate neighbours with sleep at the same load.
    pairs = []
    for slot in range(3):
        track = rows[slot::3]
        ordered = [
            (a, b)
            for a, b in zip(track, track[1:])
            if a.get("source") and b.get("source") and a["load_value"] == b["load_value"]
        ]
        changed = any(a[k] != b[k] for a, b in ordered for k in ("rest_recorded_s", "rir"))
        if not slot or (changed and (not archive or len(ordered) == len(track) - 1)):
            pairs.extend(reversed(ordered))
    if archive:
        pairs.sort(
            key=lambda pair: (
                pair[0]["set_number"] != 1,
                -datetime.fromisoformat(pair[1]["ended_at"]).timestamp(),
            )
        )
    summary = json.loads((source / "summary.json").read_text())
    for index, pair in zip(summary["brief_links"]["body"], pairs, strict=True):
        item = summary["evidence"][index]
        assert item["refs"] == [p["set_uuid"] for p in pair]
        assert item["revisions"] == [p["revision"] for p in pair]
        assert item["dates"] == [p["set_date"] for p in pair]
        assert item["body_values"] == [p["minutes"] for p in pair]
        assert item["outcome_values"] == [p["reps"] for p in pair]
        assert item["body_refs"] == [[p["source"]] for p in pair]
        assert [r[0]["revision_sha256"] for r in item["body_revisions"]] == [
            p["digest"] for p in pair
        ]
    return rid, md, rows, pairs


def selected(page, row, pair):
    stamp = f"原组修订 {row['revision']} · {row['set_uuid']}"
    expect(page.get_by_text(stamp, exact=True).first).to_be_visible()
    web.settled(page)
    current = page.get_by_test_id("stMain").inner_text()
    rest = row["rest_recorded_s"]
    assert ("实际休息未记录" if rest is None else f"实际休息 {rest:g} 秒") in current
    assert f"RIR {row['rir']:g}" in current
    for p in pair:
        assert p["source"] in current and f"主睡眠 {p['minutes']} 分钟" in current
    check_width(page)
    return {
        k: row[k]
        for k in (
            "set_uuid",
            "revision",
            "set_date",
            "set_number",
            "load_value",
            "reps",
            "rir",
            "rest_recorded_s",
            "source",
            "digest",
            "minutes",
        )
    }


def visit(page, rid, pairs, touch, target):
    control = page.locator("[data-hz-brief=body] a")
    href = control.get_attribute("href")
    params = parse_qs(urlsplit(href).query)
    assert params["report"] == [rid] and params["finding"][0].startswith("f1-body-")
    click(control, touch)
    page.get_by_role("combobox", name="核对原组的日期与时刻").wait_for(timeout=45000)
    web.settled(page)
    assert parse_qs(urlsplit(page.url).query) == params
    assert page.get_by_role("combobox", name="选择要核对的结论").count() == int(len(pairs) > 1)
    opened = []
    for i, pair in enumerate(pairs):
        if i:
            options = choose(page, "选择要核对的结论", i, len(pairs))
            for label, (a, b) in zip(options, pairs, strict=True):
                assert all(
                    t in label
                    for t in (
                        a["set_date"],
                        b["set_date"],
                        f"第 {a['set_number']} 组",
                        a["exercise_name"],
                        f"{a['minutes']}→{b['minutes']} 分钟",
                        f"{a['reps']}→{b['reps']} 次",
                    )
                ), label
        first = selected(page, pair[0], pair)
        labels = choose(page, "核对原组的日期与时刻", 1, 2)
        for p, label in zip(pair, labels, strict=True):
            assert all(
                t in label
                for t in (
                    p["set_uuid"][:8],
                    f"修订 {p['revision']}",
                    p["set_date"],
                    f"第 {p['set_number']} 组",
                    p["exercise_name"],
                    f"{float(p['load_value']):g} kg",
                    f"{p['reps']} 次",
                )
            )
        second = selected(page, pair[1], pair)
        if i == len(pairs) - 1:
            page.screenshot(path=target / "detail.png")
        opened.append(dict(first=first, second=second, labels=labels))
    click(page.get_by_role("link", name="← 返回月报概览"), touch)
    page.locator(f'article[data-hz-report-id="{rid}"]').wait_for(timeout=45000)
    web.settled(page)
    assert "finding" not in parse_qs(urlsplit(page.url).query)
    return dict(href=href, pairs=opened)


def check(page, source, target, touch, archive, rid, markdown, rows, pairs):
    name = source.name
    receipt = dict(width=check_width(page), archive=archive, report=rid, touch=touch)
    control = page.locator(".hz-body-facts .hz-pair")
    receipt["dialog"] = graph_pair(page, control, rows, pairs, touch)
    receipt["download"] = web.download_report(page, markdown, target / "download.md")
    click(page.locator(".hz-signed-text > summary"), touch)
    link = page.locator("[data-hz-brief=body] a")
    body = link.inner_text()
    assert body in markdown and "第 1 组" in body
    if not archive:
        assert all(t in body for t in CASES[name]), body
        assert "第 1 组实际休息" not in body and "最近 2 次缺少" not in body
        if name == "newweightback":
            assert body.index("本月 3 场、3 晚") < body.index("11/03→11/07")
        if name == "ab2miss":
            assert "3→1 次" not in body and "180→360" not in body
        if name == "abmissing":
            assert "3→1→2" not in body and "180→360→180" not in body
    receipt["body"] = body
    link.evaluate("e=>e.scrollIntoView({block:'center'})")
    page.screenshot(path=target / "signed.png")
    receipt["route"] = visit(page, rid, pairs, touch, target)
    assert (
        page.locator("[data-hz-review-model-calls]").get_attribute("data-hz-review-model-calls")
        == "0"
    )
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", action="store_true")
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390, 320])
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    with sync_playwright() as pw:
        browser = web.browser_launch(pw)
        for name in args.cases:
            source = args.replay.resolve() / "body" / name
            with TemporaryDirectory() as work:
                db = Path(work) / ".local/healthzip.sqlite3"
                web.copy_database(source / ".local/healthzip.sqlite3", db)
                inputs = expectations(source, db, args.archive)
                before = web.ledger(db)
                script = web.wrapper(Path(work), cutoff="2026-12-02T12:00:00+08:00")
                with isolated_app(web.ROOT, Path(work), script=script) as base:
                    for width in args.widths:
                        target = args.output / name / str(width)
                        target.mkdir(parents=True)
                        touch = width <= 390
                        context = browser.new_context(
                            viewport={"width": width, "height": 868},
                            locale="zh-CN",
                            has_touch=touch,
                            is_mobile=touch,
                            accept_downloads=True,
                        )
                        page = context.new_page()
                        errors = []
                        page.on("pageerror", lambda err: errors.append(str(err)))
                        page.route(
                            "**/*",
                            lambda r: (
                                r.continue_() if r.request.url.startswith(base + "/") else r.abort()
                            ),
                        )
                        page.set_default_timeout(12000)
                        try:
                            page.goto(base + "/?workspace=review&report=" + inputs[0])
                            page.locator(f'article[data-hz-report-id="{inputs[0]}"]').wait_for(
                                timeout=45000
                            )
                            web.settled(page)
                            result = check(page, source, target, touch, args.archive, *inputs)
                            assert not errors and before == web.ledger(db)
                            result.update(version=browser.version, ledger_unchanged=True)
                            (target / "result.json").write_text(
                                json.dumps(result, ensure_ascii=False, indent=2)
                            )
                            print("PASS", name, width, len(inputs[-1]), "pairs", flush=True)
                        except Exception:
                            page.screenshot(path=target / "failure.png")
                            (target / "failure.txt").write_text(
                                page.get_by_test_id("stMain").inner_text()
                            )
                            raise
                        finally:
                            context.close()
        browser.close()


if __name__ == "__main__":
    main()
