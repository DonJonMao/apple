"""Audit stored results only. Run with python artifacts/decision_421/scripts/audit28.py."""

import gzip
import hashlib
import json
import struct
from html import escape
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
OLD = Path("legacy_420")
SIDES = [Path(side) / "original" for side in ("before", "after")]
FIELDS = "action body brief reason followup headline reassess".split()
NAMES = ["杠铃平板卧推", "上斜哑铃卧推", "绳索夹胸"]


def read(p):
    return json.loads((BASE / p).read_text())


def link(p, title):
    assert (BASE / p).is_file(), p
    return f'<a href="{p}">{escape(title)}</a>'


def arrow(seq):
    return "→".join(str(int(x)) for x in seq)


def receipt(root, name, fresh, reading, plan):
    if fresh:
        (path,) = [
            root / x for x in ("signals", "more-phones") if (BASE / root / x / name).is_dir()
        ]
        folder = path / name
        src = path / "receipt.json"
        log = read(src)
        assert log["synthetic"] and log["real_model_calls"] == 0
        q = log["cases"][name]
        frame = q["screen"]
        assert q["unchanged"] and q["plan_before"] == q["plan_after"] and not q["errors"]
        first = q["plan_before"][0]
        assert first["exercise"] == q["selected_exercise"] == "psa.ex.barbell_bench_press"
        assert q["selected_position"] == 1 and len(first["rows"]) == 1
        row = first["rows"][0]
        assert row["set_uuid"] == q["expected_first_workset"] == q["focused_set"]
        assert row["planned"] == plan["target"] and row["revision"] == plan["revision"]
        assert all(
            r["completion_state"] == "draft" and r["reps"] is None
            for a in q["plan_after"]
            for r in a["rows"]
        )
        uuid = row["set_uuid"]
        focus = link(folder / "record-390.png", "点击后的焦点")
    else:
        (folder,) = [
            root / x / "browser" / name
            for x in ("extras", "other-views")
            if (BASE / root / x / "browser" / name).is_dir()
        ]
        src = folder / "meta.json"
        q = read(src)
        frame = q["picture"]
        assert q["real_model_calls"] == 0
        (row,) = q["first_plan"]
        assert all(
            row[k] == plan[k] for k in ("target", "revision", "set_number", "completion_state")
        )
        uuid = row["set_uuid"]
        focus = link(folder / "screen.txt", "界面文字")
    assert all(q["issued"][k] == reading[k] for k in FIELDS)
    boxes = frame["boxes"]
    screen = boxes['[data-testid="session-review"]']["text"]
    btn = boxes['[data-action="record-next"]']
    assert reading["action"] in screen and reading["body"] in screen
    assert btn["rendered"] and btn["text"] in screen and "记录杠铃平板卧推第 1 组" in btn["text"]
    if fresh:
        assert q["button_text"] == btn["text"]
    else:
        assert screen == (BASE / folder / "screen.txt").read_text()
    image = folder / "review-390.png"
    assert struct.unpack(">II", (BASE / image).read_bytes()[16:24]) == (390, 844)
    info = dict(
        receipt=str(src),
        image=str(image),
        entry=btn["text"],
        bottom=btn["bottom"],
        browser_row=uuid,
        focused=q.get("focused_set"),
        unchanged=q.get("unchanged"),
    )
    return info, screen, focus


def history(review, data, candidate):
    days = data.get("days", data.get("dates"))
    reps = data["reps"] if "reps" in data else [data["reps_each"]] * 3
    rir = data.get("rir", [2] * len(days))
    refs = []
    assert [a["exercise_name"] for a in review["actions"]] == NAMES
    for i, a in enumerate(review["actions"]):
        points = a["comparison_trajectories"][0]["points"]
        assert [p["date"] for p in points] == days
        assert [p["value"] for p in points] == reps[i]
        assert [p["rir"] for p in points] == rir
        assert points[-1]["id"] == a["history"]["records"][0]["set_uuid"]
        (plan,) = a["original_plan"]
        assert plan["set_number"] == 1 and plan["completion_state"] == "draft"
        refs.append([p["id"] for p in points])
        if candidate:
            g = review["today_reading"]["groups"][i]
            assert g["label"] == NAMES[i] + "第 1 组"
            assert g["set_uuid"] == plan["set_uuid"] and g["revision"] == plan["revision"]
            assert g["instance_id"] == a["instance_id"] and g["set_position"] == 1
            assert g["course"] == arrow(reps[i][-3:]) + " 次"
            assert [p["id"] for p in g["points"]] == refs[i][-3:]
            assert all(p["set_number"] == 1 and p["rest_recorded_s"] is None for p in g["points"])
            if 0 in rir:
                assert [p["rir"] for p in g["points"]] == rir
                direction = "减少" if rir[-1] == 0 else "增加"
                assert "自报余力" + direction + "（" + arrow(rir) + " 次）" in g["effort"]
                assert g["effort"] in review["today_reading"]["action"]
    assert len(set(sum(refs, []))) == len(days) * 3
    return refs


def verify(name, d, r):
    a = r["action"]
    sleep = d["sleep"]
    if sleep:
        count = len(d.get("days", d.get("dates")))
        assert f"同源 {count} 晚中位数 7 小时 30 分" in r["body"]
        assert f"{sleep // 60} 小时 {sleep % 60} 分" in r["body"]
        assert ("相同" if sleep == 450 else f"少 {450 - sleep} 分钟") in r["body"]
        assert r["groups"][0]["course"] in a
    if name in ("dropTrue", "dropFalse"):
        assert not r["plan_comparison"] and not r["groups"][0]["comparison"]
        assert "65 kg" in a and "60 kg × 11 次" in r["groups"][0]["current"]
        assert "上斜哑铃卧推第 1 组时（最近 12→10→8 次）" in a
    if name == "in_range":
        assert "上次 6 次在范围内" in a and "上斜哑铃卧推第 1 组" in a
        assert "下限比上次的 6 次多 2 次" in a
    if name in ("under_target", "bench_lower", "below_range"):
        assert "确认是否有意进阶" in a and r["plan_comparison"]["relation"] == "below"
    if name == "at_ceiling":
        assert "恰到上限" in a and "按当前计划" in a
    if name.startswith("level_after_drop"):
        assert "最近两次均为 6 次，低于 11 月 16 日的 12 次" in a and "回升" in a
    if name == "level_alone":
        assert "低于" not in a and "回升" not in a


def audit(name, file, rows):
    fresh = file.parent.name == "fresh"
    key = "signed" if fresh else "review"
    fields = (
        ("days", "reps_each", "plan", "sleep", "rir", "with_week")
        if fresh
        else ("dates", "reps", "prior_report", "changed_plan", "sleep")
    )
    d = {k: rows[0][k] for k in fields}
    assert all({k: v[k] for k in fields} == d for v in rows)
    prior = d.get("with_week", d.get("prior_report"))
    old, pre, new = [v[key]["today_reading"] for v in rows]
    assert all(old[k] == pre[k] for k in FIELDS)
    verify(name, d, new)
    info = dict(inputs=d, matched_420=FIELDS)
    columns = []
    for index, root in enumerate(SIDES, 1):
        sig = rows[index][key]
        path = root / file.parent / sig["frozen_result_json"]
        b = gzip.decompress((BASE / path).read_bytes())
        assert hashlib.sha256(b).hexdigest() == sig["result_sha256"]
        issue = json.loads(b)
        assert issue["review_id"] == sig["review_id"]
        review = issue["review"]
        r = review["today_reading"]
        assert r == sig["today_reading"]
        refs = history(review, d, index == 2)
        plan = review["actions"][0]["original_plan"][0]
        lo, hi = d.get("plan", [8, 12])
        expected = dict(
            load_basis="external_total_kg", load_value=60, load_unit="kg", reps_min=lo, reps_max=hi
        )
        expected.update(d.get("changed_plan") or {})
        assert plan["target"] == expected
        phone, screen, focus = receipt(root, name, fresh, r, plan)
        if index == 2:
            assert phone["bottom"] <= 844
        info[root.parts[0]] = dict(
            **phone,
            review_id=sig["review_id"],
            sha256=sig["result_sha256"],
            history_refs=refs,
            first_plan=plan,
        )
        links = [
            link(path, "签发原件"),
            link(phone["receipt"], "浏览器回执"),
            focus,
            link(root / file, "输入与输出"),
        ]
        if prior:
            links.append(link(root / file.parent / (name + ".md"), "已签周报"))
        version = "修前" if index == 1 else "修后"
        img = phone["image"]
        columns.append(f"""<section><h3>{version} · {escape(r["headline"])}</h3>
        <p>{escape(r["action"])}</p>{escape(r["body"])}
        <p><b>{escape(phone["entry"])}</b> · 修订 {plan["revision"]}</p>
        <a href="{img}"><img src="{img}" alt="{name} {version}回顾" width="390" height="844" loading="lazy"></a>
        <details><summary>完整回顾文字与首组 UUID</summary><pre>{escape(screen)}</pre>
        手机首组 {phone["browser_row"]}</details><footer>{" · ".join(links)}</footer></section>""")
    assert info["before"]["history_refs"] == info["after"]["history_refs"]
    seq = (
        ("三项均为 " + arrow(d["reps_each"]) + " 次，余力 " + arrow(d["rir"]))
        if fresh
        else " · ".join(
            s + " " + arrow(v) for s, v in zip(("平板", "上斜", "夹胸"), d["reps"], strict=True)
        )
    )
    if d["sleep"]:
        seq += f" · 当天主睡眠 {d['sleep']} 分钟"
    status = "已签周报" if prior else "未签周报"
    consequence = (
        "两版均实点记录入口，焦点落在平板第 1 组。计划、修订和实绩字段不变，三组仍为草稿。"
        if fresh
        else "两版均打开回顾，核对平板第 1 组入口和计划。未点记录按钮，未验证点击后果。"
    )
    html = f"""<article id="{name}"><a href="#top">回目录 ↑</a><h2>{name} · {status}</h2>
    <p>{seq} · {link(OLD / file, "4.20 原始对照")}</p><p>{consequence}</p>
    <div>{"".join(columns)}</div></article>"""
    return info, html, new["action"]


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    scripts = {}
    for rel in ("fresh/paired.py", "extras/holdout.py", "signals/phone.py", "extras/check_ui.py"):
        data = (BASE / OLD / rel).read_bytes()
        assert all((BASE / root / rel).read_bytes() == data for root in SIDES)
        scripts[rel] = hashlib.sha256(data).hexdigest()
    result = {}
    pages = {}
    actions = {}
    for filename, total in (("fresh/data.json", 13), ("extras/probes.json", 15)):
        file = Path(filename)
        rows = [read(p / file) for p in [OLD, *SIDES]]
        assert len(rows[0]) == total and all(v.keys() == rows[0].keys() for v in rows)
        for n in rows[0]:
            result[n], pages[n], actions[n] = audit(n, file, [v[n] for v in rows])
    assert len(result) == 28
    for group in [
        ("short_one_min", "normal_min", "short_many_min"),
        ("one_minute", "unchanged_sleep"),
        ("level_after_drop", "level_after_drop_unissued"),
        ("dropFalse", "dropTrue"),
        ("plateauFalse", "plateauTrue"),
        ("turnFalse", "turnTrue"),
    ]:
        assert len({actions[k] for k in group}) == 1
    clicks = sum(bool(x["after"]["focused"]) for x in result.values())
    assert clicks == 13
    assert (
        sum(x["inputs"].get("with_week", x["inputs"].get("prior_report")) for x in result.values())
        == 14
    )
    audit_data = dict(
        each_version=dict(opened=28, clicked_without_changes=clicks, opened_only=15, weekly=14),
        scripts_sha256=scripts,
        cases=result,
    )
    (BASE / "checks/original.json").write_text(
        json.dumps(audit_data, ensure_ascii=False, indent=2) + "\n"
    )
    nav = " ".join(f'<a href="#{n}">{n}</a>' for n in pages)
    page = (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>28 组练前回顾 · HealthZIP 4.21</title>
    <style>
    body{font:16px/1.65 system-ui,sans-serif;max-width:1040px;margin:auto;padding:1rem;background:#f1f6f6;color:#192e3b;overflow-wrap:anywhere}
    a,b{color:#006558}article,header{padding:clamp(.7rem,2vw,1.6rem);margin:1rem 0;background:white;border-radius:14px}
    h1,h2{line-height:1.3}nav a{display:inline-block;padding:.25rem .55rem;background:#e4f3ee;border-radius:6px;margin:.15rem}
    div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr));gap:1rem}
    section{display:flex;flex-direction:column;padding:1rem;background:#f4f7fa;border-radius:10px}
    section>a{margin-top:auto}section+section{background:#eff9f6}img{width:100%;max-width:390px;height:auto;display:block;margin:auto}
    summary{cursor:pointer;padding:.7em 0}pre{white-space:pre-wrap;font:inherit}article:target{outline:2px solid #198571}
    </style><header id="top">HEALTHZIP　 /　4.21　 /　练前回顾
    <h1>28 组旧输入，逐组看修前修后</h1>
    <p>仓库 decision_420/after 的四份脚本在两版使用相同字节。逐例比对输入，修前的标题、摘要、跟进、行动、理由、改判与身体提示均与 4.20 留存文字一致。未使用 4.20 回放压缩包。</p>
    <p>每版 28 组均用 Chromium 打开 390 × 844 工作台，14 组已有周报。有三场历史的 13 例实点首组，四场历史的 15 例只打开。未提交实绩。独立运行的手机和签发样本各用本场 UUID。</p>
    <p>修后核对 84 个动作首组和最近 252 条对应记录。平板换重仍能看上斜回落，余力 0 保留，449 分钟在两组分别对照 3 晚和 4 晚。点图可看原尺寸。</p>
    <p><a href="checks/original.json">核验结果与原组 ID</a> · <a href="scripts/audit28.py">复核脚本</a> · <a href="scripts/replay28.sh">回放脚本</a></p>
    <nav>"""
        + nav
        + "</nav></header>"
        + "".join(pages.values())
        + "</html>"
    )
    (BASE / "original.html").write_text(page)
    print(audit_data["each_version"])


if __name__ == "__main__":
    main()
