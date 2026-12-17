"""Check the 14 synthetic replay.py minimal cases in the real Streamlit review UI.

PYTHONPATH=src:.:tools:tests/training python tools/summary_navigation_4292.py \
    <replay-output>/minimal <fresh-output> [case ...] [--width 390]
"""

import argparse
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import monthly_report_v3_browser as web
from playwright.sync_api import sync_playwright
from report_navigation_429r import click, interact, read
from strength_workbench_browser_check import isolated_app

BENCH = "psa.ex.barbell_bench_press"
PULL = "psa.ex.lat_pulldown"


def originals(source, marks):
    """Associate the fixture writer's chronological raw rows with its input, before using chart groups."""
    expected = [
        (day["day"], action, position, value)
        for day in read(source / "input.json")["history"]
        for action in day["acts"]
        for position, value in enumerate(action["reps"], 1)
    ]
    records = read(source / "raw.json")
    raw = {r["set_uuid"]: r for r in records}
    assert len(records) == len(raw) == len(marks) and raw.keys() == marks.keys()
    visits = defaultdict(dict)
    for row, (date, action, pos, value) in zip(records, expected, strict=True):
        uid = row["set_uuid"]
        mark = marks[uid]
        assert (
            row["ended_at"] == mark["occurred_at"] and row["ended_at"][:10] == date == mark["date"]
        )
        assert row["revision"] == mark["revision"] and row["reps"] == mark["value"] == value
        assert float(row["load_value"]) == mark["load_value"] == action["load"]
        assert row["session_exercise_id"] == mark["session_exercise_id"]
        assert mark["exercise_id"] == action["ex"] and mark["set_position"] == pos
        assert mark["rir"] == action.get("rir", 2)
        assert mark["rest_seconds"] == (action.get("rest", 180) if pos > 1 else None)
        visits[action["ex"]].setdefault(date, []).append(uid)
    assert len(visits[BENCH]) == 4 and all(len(v) == 4 for v in visits[BENCH].values())
    return raw, visits


def compact(text):
    return re.sub(r"\s+", "", text).replace("–", "-")


def bench_reading(text, sessions, *, signed=False):
    """Require actual conditions beside this movement, outside the individual visit rows."""
    line = compact(text)
    issues = []
    loads = [session["load"] for session in sessions]
    slots = [s["reps"] for s in sessions]
    changed_load = len(set(loads)) > 1
    if changed_load:
        task = f"{len(slots[0])}×{slots[0][0]}"
        if not all(x in line for x in (task, f"{loads[0]:g}→{loads[-1]:g}kg")):
            issues.append("换重与组次")
        if signed and not all(x in line for x in ("4场均完成", "仅1场", "跨负荷不判同重升降")):
            issues.append("换重场数和限制")
    elif len({sum(row) for row in slots}) == 1:
        total = f"{sum(slots[0])}次"
        if total not in line:
            issues.append(total)
        for name, i in (("首组", 0), ("第3组", 2), ("末组", -1)):
            fact = f"{name}{slots[0][i]}→{slots[-1][i]}"
            if fact not in line:
                issues.append(fact)
        if slots[-1][-1] == slots[-2][-1] and "最近两场持平" not in line:
            issues.append("最近两场末组持平")
    else:
        start, end = slots[0][0], slots[-1][0]
        if f"{start}→{end}" not in line and f"从{start}次增加到{end}次" not in line:
            issues.append("首组增加")
        start, end = slots[0][-1], slots[-1][-1]
        if start != slots[0][0] and not (
            f"{start}→{end}" in line or f"从{start}次" in line and f"均为{end}次" in line
        ):
            issues.append("末组增加")
    rir = [s.get("rir", 2) for s in sessions]
    rest = [s.get("rest", 180) for s in sessions]
    if None in rir:
        covered = len(rir) - rir.count(None)
        if "余力" not in line or f"{covered}/{len(rir)}场" not in line or "3→0" in line:
            issues.append("余力覆盖")
    elif len(set(rir)) > 1:
        if "余力" not in line or f"{rir[0]}→{rir[-1]}" not in line:
            issues.append("余力变化")
    elif "3→0" in line:
        issues.append("不应有余力变化")
    if len(set(rest)) > 1:
        if not re.search(
            r"(第2(?:、3、|-|至)4组|后3组)[^。]*休[^。]*" + f"{rest[0]}→{rest[-1]}", line
        ):
            issues.append("实休组位与变化")
    elif "180→360" in line:
        issues.append("不应有实休变化")
    if "跨场记录不足" in line:
        issues.append("重复逐组限制")
    return issues


def check_visit(text, day, action):
    """Verify the displayed visit independently of the signed directory entry."""
    line = compact(text).split("·计划", 1)[0]
    vector = action["reps"]
    reps = (
        f"{len(vector)}×{vector[0]}"
        if len(set(vector)) == 1
        else "/".join(map(str, vector)) + f"次（共{sum(vector)}次）"
    )
    if len(vector) == 1:
        reps = f"{vector[0]}次"
    rir = action.get("rir", 2)
    reserve = "未填" if rir is None else str(rir)
    assert line.startswith(f"{int(day[5:7])}/{int(day[8:])}")
    assert reps in line and f"自报余力{reserve}" in line, text
    if len(vector) > 1:
        positions = "、".join(str(i) for i in range(2, len(vector) + 1))
        assert f"第{positions}组手记实休{action.get('rest', 180)}秒" in line, text
    if action["ex"] == BENCH:
        assert f"合计外重{action['load']:g}kg" in line, text


def check(page, source, folder, base, width, version):
    touch = width < 600
    signed = read(source / "result.json")
    summary = read(source / "summary.json")
    identity = signed["report"]
    graph = summary["graph"]
    marks = graph["marks"]
    raw, visits = originals(source, marks)
    actions = {
        (day["day"], a["ex"]): a
        for day in read(source / "input.json")["history"]
        for a in day["acts"]
    }
    bench = [a for a in actions.values() if a["ex"] == BENCH]
    pull = [a["reps"][-1] for a in actions.values() if a["ex"] == PULL]
    declining = bool(pull and pull[-3] > pull[-2] > pull[-1])
    recent = [v[-1] for v in list(visits[PULL].values())[-3:]] if declining else []
    refs = {key: {uid for v in days.values() for uid in v} for key, days in visits.items()}
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(10000)
    page.route(
        "**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort()
    )
    page.goto(base + "/?workspace=review&report=" + identity)
    entry = page.locator(f'article[data-hz-report-id="{identity}"]')
    entry.wait_for(timeout=45000)
    web.settled(page)
    assert not entry.get_attribute("data-hz-fallback")
    folder.mkdir(parents=True, exist_ok=False)
    page.screenshot(path=folder / "default.png")
    issues, proofs, directories, headers = [], {}, {}, {}
    result = dict(
        width=width,
        touch=touch,
        chromium=version,
        report_id=identity,
        graph=graph["version"],
        sets=len(raw),
        issues=issues,
        proofs=proofs,
        directories=directories,
        headers=headers,
        overview=entry.locator(".hz-overview").all_inner_texts(),
    )

    def verify(role, text, *, signed=False):
        # Another exercise cannot supply the bench's RIR, load or rest wording.
        name = marks[next(iter(refs[BENCH]))]["exercise"]
        assert name in text
        # Multi-task headers may name this movement twice, once in the title
        # and again before its qualifications below the area totals.
        names = {m["exercise"] for m in marks.values()}
        fields = re.split("(" + "|".join(map(re.escape, names)) + ")", text)
        fragment = "。".join(fields[i + 1] for i in range(1, len(fields), 2) if fields[i] == name)
        issues.extend(f"{role} · {note}" for note in bench_reading(fragment, bench, signed=signed))

    def show(role, control, expected, priority=()):
        proof = interact(page, control, role, expected, folder, raw, graph, touch, primary=priority)
        visible = proof["visible"]
        assert len(proof["originals"]) == len(set(expected))
        for row in proof["originals"]:
            mark = marks[row["id"]]
            line = compact(row["text"])
            assert f"第{mark['set_position']}组" in line and f"{mark['value']:g}次" in line
            assert "自报余力" + mark["rir_label"] in line
            rest = "未填" if mark["rest_seconds"] is None else f"手记{mark['rest_seconds']:g}秒"
            assert "实际休息" + rest in line, row
        proofs[role] = dict(
            trigger=proof["trigger"],
            focus_returned=proof["focus_returned"],
            visible=visible,
            revisions={r["id"]: r["revision"] for r in proof["originals"]},
        )

    def layout():
        return page.evaluate("""()=>Math.max(...[document.documentElement,
            document.querySelector('[data-testid=stMain]'),document.querySelector('.hz-decisions')]
            .map(e=>e.scrollWidth-e.clientWidth))""")

    assert layout() == 0
    overview = entry.locator(".hz-highlight-line")
    if len(visits) > 1:
        assert graph["overview"]["total"] in result["overview"][0]
        assert overview.count() == len(graph["overview"]["highlights"])
        named = set()
        for i, item in enumerate(graph["overview"]["highlights"]):
            link = overview.nth(i)
            assert item["text"] in link.inner_text()
            (exercise,) = {marks[r]["exercise_id"] for r in item["refs"]}
            assert marks[item["refs"][0]]["exercise"] in link.inner_text()
            named.add(exercise)
            expected = refs[exercise]
            if exercise == BENCH:
                verify("overview", link.inner_text())
            if exercise == PULL and declining:
                if "连续2次回落" not in compact(link.inner_text()) or item["refs"] != recent:
                    issues.append("overview · 下拉连续回落的三个原组")
                else:
                    expected = recent
            show(f"overview-{i}", link, expected)
            if graph["version"] == "working-set-graph-9":
                intro = entry.locator(".hz-proof-list > strong, .hz-proof-list > .hz-note")
                assert "".join(intro.all_text_contents()).count(item["text"]) == 1
        assert BENCH in named
        if declining and PULL not in named:
            issues.append("overview · 未见下拉连续回落")
    else:
        assert (
            not overview.count()
            and graph["overview"]["total"] in entry.locator(".hz-header").inner_text()
        )

    visited = []
    for index, scope in enumerate(graph["scopes"]):
        label = scope["label"]
        if len(graph["scopes"]) > 1:
            tab = entry.locator(".hz-area").filter(has_text=label)
            click(tab, touch)
            assert tab.get_attribute("aria-pressed") == "true"
        header = entry.locator(".hz-header")
        title = header.locator(".hz-finding")
        headers[label] = header.inner_text()
        highlight = scope.get("highlight")
        assert (highlight["title"] if highlight else scope["titles"]["month"]) in title.inner_text()
        area = {r for item in scope["progress"] for r in item["refs"]}
        assert area == set(scope["finding_refs"]["month"])
        if area & refs[BENCH]:
            verify("area", headers[label])
            assert refs[BENCH] <= area and not area & refs.get(PULL, set())
            if len({a["load"] for a in bench}) > 1:
                assert compact(entry.inner_text()).count("67.5kg在所列场次中仅1场") == 1
        priority = recent if area.intersection(recent) else []
        header.evaluate("e=>e.scrollIntoView({block:'center'})")
        page.screenshot(path=folder / f"section-{index}.png")
        show(f"title-{index}", title, area, priority)
        if priority:
            assert highlight["refs"] == recent
            assert "第3组连续2次回落，10→8次" in compact(title.inner_text())
            dots = entry.locator(".hz-mini-point")
            assert dots.count() == len(recent)
            for i, uid in enumerate(recent):
                assert f"{pull[i - 3]} 次" in dots.nth(i).inner_text()
                show(f"decline-{i}", dots.nth(i), [uid], [uid])

        cards = entry.locator(".hz-entry")
        assert cards.count() == len(scope["progress"])
        for j, task in enumerate(scope["progress"]):
            (exercise,) = {marks[r]["exercise_id"] for r in task["refs"]}
            assert set(task["refs"]) == refs[exercise]
            card = cards.nth(j)
            button = card.locator("summary")
            if cards.count() > 1:
                assert task["title"] in button.inner_text()
            click(button, touch)
            visits_ui = card.locator(".hz-visit")
            visits_ui.first.wait_for()
            assert visits_ui.count() == len(task["rows"]) == len(visits[exercise])
            directories[exercise] = card.inner_text()
            if exercise == BENCH:
                card.evaluate("e=>e.scrollIntoView({block:'start'})")
                page.screenshot(path=folder / "directory.png")
            for k, (day, ids) in enumerate(visits[exercise].items()):
                row = task["rows"][k]
                assert row["date"] == day and row["refs"] == ids
                displayed = visits_ui.nth(k).inner_text()
                assert row["text"] in displayed
                check_visit(displayed, day, actions[day, exercise])
                show(f"visit-{index}-{j}-{k}", visits_ui.nth(k), ids)
                visited.extend(ids)
            assert layout() == 0
            click(button, touch)
    assert sorted(visited) == sorted(raw)
    expected = (source / "month.md").read_text(encoding="utf8")
    downloaded = folder / "download.md"
    result["download"] = web.download_report(page, expected, downloaded)
    assert result["download"]["sha256"] == signed["sha256"]
    opening = (
        downloaded.read_text(encoding="utf8")
        .split("## 本月判断\n", 1)[1]
        .split("\n## 下一步", 1)[0]
    )
    finding = summary["brief"]["finding"]
    assert finding in opening and finding == signed["brief"]["finding"]
    verify("download", finding, signed=True)
    if declining and "第3组连续2次回落，10→8次" not in compact(finding):
        issues.append("download · 下拉连续回落")
    assert not errors and layout() == 0, errors
    result.update(overflow=0, directory_originals=len(visited), page_errors=errors)
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(source.name, width, "dialogs", len(proofs), "originals", len(visited), issues, flush=True)
    return len(issues)


def run(browser, source, output, widths):
    assert (source / "input.json").is_file() and (source / "raw.json").is_file()
    issues = 0
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        db = folder / ".local/healthzip.sqlite3"
        web.copy_database(source / ".local/healthzip.sqlite3", db)
        before = web.ledger(db)
        with isolated_app(Path(__file__).resolve().parents[1], folder) as base:
            for width in widths:
                context = browser.new_context(
                    viewport={"width": width, "height": 844 if width < 600 else 940},
                    has_touch=width < 600,
                    is_mobile=width < 600,
                    locale="zh-CN",
                    accept_downloads=True,
                )
                try:
                    issues += check(
                        context.new_page(),
                        source,
                        output / str(width),
                        base,
                        width,
                        browser.version,
                    )
                finally:
                    context.close()
        assert before == web.ledger(db)
    (output / "ledger.json").write_text(json.dumps(dict(before, unchanged=True), indent=2))
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--width", type=int, action="append")
    args = parser.parse_args()
    cases = args.cases or sorted(p.parent.name for p in args.data.glob("*/input.json"))
    if not args.cases:
        assert len(cases) == 14
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROME"))
        try:
            return sum(
                run(browser, args.data / key, args.output / key, args.width or (390, 1440, 320))
                for key in cases
            )
        finally:
            browser.close()


if __name__ == "__main__":
    raise SystemExit(int(bool(main())))
