"""Walk every signed text link and option in the synthetic 56-case matrix.

Run from the checkout with PYTHONPATH=src:. python tools/monthly_link_walk.py MATRIX OUT.
The matrix directory is read-only. Each Streamlit app works on its own temporary copy.
"""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir, closing
from datetime import datetime
from html.parser import HTMLParser
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from traceback import format_exc
from urllib.parse import parse_qs, urlsplit

from streamlit.testing.v1 import AppTest

from tests.muscle_judgment_fixture import BENCH, PULLDOWN, ROW

APP = Path("app.py").resolve()
NAMES = {ROW: "坐姿绳索划船", PULLDOWN: "高位下拉", BENCH: "杠铃平板卧推"}
CASES = [
    f"{course}_{order}_e{effort}r{rest}b{bench}"
    for course, order, effort, rest, bench in product(
        ("none", "flat", "up", "down"), ("first", "last"), (0, 1), (0, 1), (0, 1)
    )
    if course != "none" or order == "first"
]


class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.role = None
        self.current = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "data-hz-brief" in attributes:
            self.role = attributes["data-hz-brief"]
        if tag == "a":
            self.current = dict(href=attributes["href"], label="", role=self.role)

    def handle_data(self, text):
        if self.current is not None:
            self.current["label"] += text

    def handle_endtag(self, tag):
        if tag == "a":
            self.links.append(self.current)
            self.current = None


def _raw(source, destination):
    file = source / ".local" / "healthzip.sqlite3"
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        with closing(sqlite3.connect(destination)) as copy:
            db.backup(copy)
        rows = db.execute("""SELECT * FROM strength_set WHERE set_type='work' AND completion_state='completed'
                           AND deleted_at IS NULL ORDER BY ended_at""")
        originals = {r["set_uuid"]: dict(r) for r in rows}
        reports = db.execute("SELECT report_id,markdown FROM joint_period_report").fetchall()
        (report,) = reports
    return originals, report["report_id"], report["markdown"]


def expected(raw):
    grouped = {key: [uid for uid, r in raw.items() if r["exercise_id"] == key] for key in NAMES}
    assert [raw[u]["reps"] for u in grouped[ROW]] == [
        8,
        8,
        8,
        8,
        9,
        8,
        8,
        7,
        10,
        8,
        8,
        6,
        11,
        8,
        7,
        6,
    ]
    assert len(grouped[PULLDOWN]) in (0, 12) and len(grouped[BENCH]) in (0, 1)
    tail = [u for u in grouped[PULLDOWN] if raw[u]["set_number"] == 3]
    fall = [raw[u]["reps"] for u in tail] == [10, 10, 9, 8]
    claims = {"row": grouped[ROW]}
    if grouped[BENCH]:
        claims["bench"] = grouped[BENCH]
    if fall:
        claims["fall"] = tail[-3:]
        claims["other_slots"] = [
            u for slot in (1, 2) for u in grouped[PULLDOWN] if raw[u]["set_number"] == slot
        ]
    elif tail:
        claims["pull"] = grouped[PULLDOWN]
    # The check covers slot 3 across visits. Without the extra session,
    # the local consecutive decline is the sole follow-up.
    tasks = {PULLDOWN} if fall else {ROW}
    if fall and grouped[BENCH]:
        tasks.add(ROW)
    order = dict.fromkeys(r["exercise_id"] for r in raw.values() if r["exercise_id"] in tasks)
    claims["action"] = [
        u for task in order for u in reversed(grouped[task]) if raw[u]["set_number"] == 3
    ]
    return claims


def visit(params):
    page = AppTest.from_file(str(APP), default_timeout=55)
    page.query_params.update(params)
    page.run()
    assert not page.exception and not page.error, (page.exception, page.error)
    return page


def _box(page):
    (widget,) = [w for w in page.selectbox if w.label == "核对原组的日期与时刻"]
    return widget


def _load(row):
    amount = float(row["load_value"])
    return f"第 {amount:g} 档" if row["load_unit"] == "level" else f"合计外重{amount:g} kg"


def _time(row):
    return datetime.fromisoformat(row["ended_at"]).strftime("%Y-%m-%d %H:%M")


def _option(text, row):
    values = [
        _time(row),
        NAMES[row["exercise_id"]],
        f"第 {row['set_number']} 组",
        _load(row),
        f"{row['reps']} 次",
        f"修订 {row['revision']}",
        row["set_uuid"][:8],
    ]
    assert all(v in text for v in values), (text, values)


def _details(page, report, row, label):
    assert not page.exception and not page.error, (page.exception, page.error)
    uid = row["set_uuid"]
    md = [block.value for block in page.markdown]
    captions = [c.value for c in page.caption]
    assert f"原组修订 {row['revision']} · {uid}" in captions
    assert f"已完成 · {_time(row)} · Asia/Shanghai" in captions
    assert f"{NAMES[row['exercise_id']]} · 第 {row['set_number']} 组" in md
    actual = f"{_load(row)} × {row['reps']} 次 · RIR {row['rir']:g}"
    assert f"**{actual}**" in md, actual
    rest = row["rest_recorded_s"]
    target = f"实际休息 {rest:g} 秒" if rest is not None else "实际休息未记录"
    assert any(c.endswith(target) for c in captions), (target, captions)
    assert any(
        f'data-hz-selected-set-ids="{uid}"' in m
        and f'data-hz-selected-report-id="{report}"' in m
        and f'data-hz-selected-session-id="{row["session_id"]}"' in m
        for m in md
    )
    assert label.strip() in [m.strip() for m in md]
    return [uid, row["revision"], _time(row), row["set_number"], actual, target]


def follow(report, link, claims, raw):
    href = urlsplit(link["href"])
    assert not href.scheme and not href.netloc and not href.path
    query = parse_qs(href.query, strict_parsing=True)
    assert set(query) == {"workspace", "report", "finding"} and all(
        len(v) == 1 for v in query.values()
    )
    params = {k: v[0] for k, v in query.items()}
    assert params["workspace"] == "review" and params["report"] == report
    page = visit(params)
    options = list(_box(page).options)
    by_option = {uid[:8]: uid for uid in raw}
    assert len(by_option) == len(raw)
    ids = [by_option[s.rsplit(" · ", 1)[-1]] for s in options]
    assert len(ids) == len(set(ids))
    (kind,) = [kind for kind, refs in claims.items() if set(ids) == set(refs)]
    assert (kind == "action") == (link["role"] == "action")
    assert ids == claims[kind], (kind, ids, claims[kind])
    label = link["label"]
    if kind == "row":
        assert all(t in label for t in ("坐姿绳索划船", "32 次", "8→11", "8→6"))
        assert "高位下拉" not in label and "卧推" not in label
    if kind == "fall":
        assert "高位下拉" in label and "第 3 组" in label
    if kind == "bench":
        assert "卧推" in label
    if kind == "pull":
        assert "高位下拉" in label
    if kind == "other_slots":
        assert "1、2" in label
    if kind == "action":
        assert all(NAMES[raw[u]["exercise_id"]] in label for u in ids)
    selected = []
    for index, uid in enumerate(ids):
        _option(options[index], raw[uid])
        if index:
            page = _box(page).select_index(index).run()
        assert _box(page).value == uid and list(_box(page).options) == options
        selected.append(_details(page, report, raw[uid], label))
    return dict(**link, kind=kind, default=ids[0], selections=selected)


def walk(source):
    with TemporaryDirectory() as folder, chdir(folder):
        Path(".local").mkdir()
        raw, report, markdown = _raw(source, Path(".local/healthzip.sqlite3"))
        claims = expected(raw)
        entry = visit({"workspace": "review", "report": report})
        (signed,) = [m.value for m in entry.markdown if "data-hz-monthly-first-finding" in m.value]
        found = Anchors()
        found.feed(signed)
        links = []
        for link in found.links:
            assert link["label"] in markdown
            links.append(follow(report, link, claims, raw))
        assert set(claims) == {entry["kind"] for entry in links}
        return dict(report=report, links=links)


def run(pair):
    source, destination = pair
    # AppTest installs app.py as __main__. Restore the worker module so
    # multiprocessing can resolve its next task by the original module name.
    owner = sys.modules["__main__"]
    try:
        row = dict(case=source.name, passed=True, **walk(source))
    except Exception:
        row = dict(case=source.name, passed=False, failure=format_exc())
    finally:
        sys.modules["__main__"] = owner
    (destination / (source.name + ".json")).write_text(
        json.dumps(row, ensure_ascii=False, indent=2)
    )
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    cases = args.case or CASES
    args.out.mkdir(exist_ok=True, parents=True)
    counts, options = Counter(), Counter()
    failed = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for item in pool.map(
            run, [(args.matrix.resolve() / name, args.out.resolve()) for name in cases]
        ):
            if not item["passed"]:
                failed.append(item["case"])
                print(item["case"], item["failure"], flush=True)
                continue
            for link in item["links"]:
                counts[link["kind"]] += 1
                options[link["kind"]] += len(link["selections"])
            print(item["case"], "passed", sum(options.values()), flush=True)
    result = dict(cases=len(cases), failed=failed, links=counts, options=options)
    print(result)
    (args.out / "summary.json").write_text(json.dumps(result, indent=2))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
