"""No app imports. Recompute adoption checks from the archived UI, signed and service data."""

import gzip
import hashlib
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES = {
    "last_met_only": (
        "第 1 组 6 次，第 2 组 12 次",
        "第 1 组先核对目标。第 2 组到了上限，只有它的计划可以改。",
        "下限比上次",
        "第 2 组 · 上次 12 次达到上限",
    ),
    "first_met_only": (
        "第 1 组 12 次，第 2 组 6 次",
        "两组表现对调，只有第 1 组可改。第 2 组保留原目标。",
        "上次达到今天计划上限",
        "第 2 组上次 6 次",
    ),
    "same_trial": (
        "原计划已经是 65 kg × 8 次",
        "同一方案不产生新目标或成功采纳。实绩仍待本人填写。",
        "已在计划中",
        "实记录",
    ),
    "above_candidate": (
        "今天原计划 70 kg",
        "历史为 60 kg。核对今天是否仍要调整，再由本人确认写入。",
        "相比上次实绩",
        "相比今天计划",
    ),
    "reduced_load": (
        "今天原计划 50 kg",
        "同一历史记录，改成 65 kg 相比今天原计划增加 15 kg。",
        "相比上次实绩",
        "相比今天计划",
    ),
    "sore": (
        "只报胸部酸痛很强",
        "无疼痛、无疲劳仍保留酸痛限制。重新核对并签发前无采纳入口。",
        "先确认是否影响",
        "先处理已记录的限制",
    ),
    "normal": (
        "同一组达到上限",
        "第一次明确确认改变本组计划。另一标签页的旧选项失效，两页都保留各自草稿。",
        "上次达到今天计划上限",
        "相比原计划和上次实绩",
    ),
    "no_upper": ("两组都是 6 次", "没有到达上限的全部保留原计划。", "下限比上次", "当前没有获许可"),
    "unlicensed": (
        "未授予测试许可",
        "即使数字到上限，也没有可写入的选项。",
        "上次达到今天计划上限",
        "当前没有获许可",
    ),
}
STALE = {
    "revoked": "撤销规则许可",
    "locked": "另一标签页已保存首组",
    "corrected": "订正上次的记录",
    "sore": "新增酸痛自报",
    "fatigue": "新增疲劳自报",
}
EXPECTED = {
    "first_met_only": ["direct", "other_group"],
    "last_met_only": ["other_group", "direct"],
    "same_trial": ["already_planned"],
    "sore": ["state_review"],
    "normal": ["direct"],
    "reduced_load": ["check_plan"],
    "above_candidate": ["check_plan"],
    "no_upper": [],
    "unlicensed": [],
}
VERSION = {"before": "4.21", "after": "4.22"}


def read(path):
    return json.loads((ROOT / path).read_bytes())


def link(path, title):
    assert (ROOT / path).is_file(), path
    return f'<a href="{escape(path)}">{escape(title)}</a>'


def choice(case, stage):
    old = stage == "before"
    data = read(f"{stage}/ui/{case}/ui.json")
    service = read(stage + "/options.json")[case]
    assert (
        data.get("inputs", data.get("input"))
        == service["inputs"]
        == read("before/options.json")[case]["inputs"]
    )
    events = data.get("adoptions", []) if old else data["after"]["adoptions"]
    position = {
        "last_met_only": 2,
        "first_met_only": 1,
        "normal": 1,
        "reduced_load": 1,
        "above_candidate": 1,
    }.get(case)
    target = position
    if old:
        if case in ("same_trial", "sore"):
            position = target = 1
        if case == "last_met_only":
            target = 1
        if case == "first_met_only":
            target = 2
    assert len(events) == int(bool(position)), (case, stage)
    before = data["before"] if old else data["before"]["sets"]
    after = data.get("after", []) if old else data["after"]["sets"]
    if position:
        (event,) = events
        assert event["source_set_id"] == data["sources"][position - 1]
        assert event["target_set_uuid"] == data["targets"][target - 1]
        for n, (b, a) in enumerate(zip(before, after, strict=True), 1):
            if n == target:
                assert a["planned"] == dict(b["planned"], load_value=65.0, reps_min=8, reps_max=8)
                assert (
                    a["revision"] == b["revision"] + 1 and event["revision_after"] == a["revision"]
                )
            else:
                assert a == b
            assert a["load_value"] is a["reps"] is None and a["completion_state"] == "draft"
    if not old:
        signed = json.loads(
            gzip.decompress((ROOT / f"after/ui/{case}/signed.json.gz").read_bytes())
        )
        assert data["passed"] and not data["errors"] and not data["model_calls"]
        assert data["first"] == data["targets"][0] and signed["review_id"] == data["issue"]
        assert data["draft"] == ["57.5", "9", "1"]
        assert data["after"]["updates"] == len(events) and not data["before"]["updates"]
        assert all(row["rir"] is None for row in after)
        (action,) = signed["actions"]
        assert action["daily_decisions"]["input_record_ids"] == data["sources"]
        for view in data["views"]:
            assert (
                view["width"] >= view["scroll"]
                and view["page_width"] >= view["page_scroll"]
                and not view["badControls"]
            )
            raw = (ROOT / f"after/ui/{case}" / view["file"]).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == view["sha256"]
        access = []
        for n, g in enumerate(action["groups"], 1):
            assert g["set_uuid"] == before[n - 1]["set_uuid"] == data["targets"][n - 1]
            for opt in g["options"]:
                if opt["load"] is None:
                    continue
                bind = opt["confirmation"]
                status = bind["status"]
                access.append(status)
                source = opt["basis"]["source_observation"]
                assert data["sources"][bind["source_position"] - 1] == source["set_uuid"]
                assert bind["target_position"] == n
                if status in ("direct", "check_plan"):
                    assert n == position == target == bind["source_position"]
                    assert event["revision_before"] == g["original_target"]["revision"]
                    assert (
                        event["source_revision"] == source["revision"]
                        and event["review_id"] == data["issue"]
                    )
                    assert (
                        event["instance_id"] == action["instance_id"]
                        and event["strategy"] == opt["strategy"]
                    )
                    assert event["plan_checked"] == (status == "check_plan")
                    assert event["source_work_position"] == event["target_work_position"] == n
        assert access == EXPECTED[case], (case, access)
        assert bool(data["has_shortcut"]) == bool(position)
        assert [(x["source"], x["target"]) for x in service["menu"]] == (
            [(position, target)] if "direct" in access else []
        )
        if not position:
            assert data["before"] == data["after"] and not data["entries"]["advice"]
        else:
            for entry in ("advice", "view-review-options"):
                (c,) = data["entries"][entry]
                assert c["source"] == c["target"] == position and c["id"] == event["candidate_id"]
        if case == "normal":
            assert data["second_tab_status"] == "error" and data["other_draft"] == ["53", "6", "0"]
        if case in ("sore", "same_trial"):
            assert "没有获许可" not in data["advice"]
        if case == "last_met_only":
            assert "本组有可选进阶" not in data["summary"]
    text = (data["summary"] + "\n" + data["advice"]).splitlines()
    if old:
        lines = [next(line for line in data["summary"].splitlines() if line)]
        if position:
            lines.append(next(line for line in data["advice"].splitlines() if "可选进阶" in line))
        else:
            lines.append(next(line for line in data["advice"].splitlines() if "没有获许可" in line))
    else:
        lines = [next(line for line in text if phrase in line) for phrase in CASES[case][2:]]
    return dict(
        position=position,
        target=target,
        adoptions=events,
        before=before,
        after=after,
        summary=data["summary"],
        advice=data["advice"],
        lines=lines,
        sources=data["sources"],
        targets=data["targets"],
        inputs=service["inputs"],
        direct=service["menu"],
        status=EXPECTED[case] if not old else None,
    )


def checks():
    assert __debug__ and len(CASES) == 9
    result = {key: {stage: choice(key, stage) for stage in VERSION} for key in CASES}
    repeats = {}
    for mode, n in (("normal", 1), ("same", 0)):
        repeats[mode] = {}
        for stage in VERSION:
            data = read(f"{stage}/repeat_{mode}.json")
            events = data["adoptions"]
            count = 3 if stage == "before" else n
            assert len(events) == count and len(data["cycles"]) == 3
            versions = [data["start"]["revision"]] + [
                cycle["after"]["revision"] for cycle in data["cycles"]
            ]
            assert versions == ([1, 2, 3, 4] if stage == "before" else [1, 1 + n, 1 + n, 1 + n])
            if stage == "after":
                assert data["passed"] and len(set(c["review_id"] for c in data["cycles"])) == 3
                assert all(
                    "已在计划中" in c["summary"] and "已在计划中" in c["detail"]
                    for c in data["cycles"][n:]
                )
            else:
                assert len(set(e["review_id"] for e in events)) == 3
            repeats[mode][stage] = dict(adoptions=count, versions=versions)
    stale = {}
    for case in STALE:
        d = read(f"after/stale/{case}/receipt.json")
        assert d["passed"] and d["response"] == "error" and d["before"] == d["after"]
        assert d["after"]["updates"] == 0 and not d["after"]["adoptions"]
        if case != "locked":
            assert d["draft"] == ["54", "11", "0"]
        else:
            assert d["after"]["sets"][0]["reps"] == 7
        stale[case] = next(line for line in d["message"].splitlines() if "输入已保留" in line)
    previous = {}
    for mode in ["apply", "unlicensed", "multiple", "unknown", "warmup", "plan", "pain"]:
        d = read(f"regression/{mode}/receipt.json")
        assert d["after"] and d["draft"] == ["57.5", "9", "1"] and not d["model_calls"]
        events = [
            e for e in d["after_click"]["edits"] if e["action"] == "apply_session_review_option"
        ]
        assert len(events) == int(mode in ("apply", "multiple", "warmup"))
        assert len(d["candidates"]) == {"unlicensed": 0, "multiple": 2}.get(mode, 1)
        if mode == "warmup":
            assert "上限" in d["summary"] and "12 次" in d["summary"]
        previous[mode] = len(events)
    saved = read("record/receipt.json")
    assert len(saved["results"]) == 3 and not saved["model_calls"]
    for record in saved["results"]:
        row = record["actual"]
        assert not record["errors"] and row["completion_state"] == "completed"
        assert float(row["load_value"]) == 45 and row["reps"] == 9 and row["rir"] == 1
    return dict(
        cases=result,
        repeat=repeats,
        rejected=stale,
        legacy=previous,
        saved=[r["actual"] for r in saved["results"]],
    )


def plan(row):
    p = row["planned"]
    lo = p["reps_min"]
    hi = p["reps_max"]
    reps = str(lo) if lo == hi else f"{lo}–{hi}"
    return f"{p['load_value']:g} {p['load_unit']} × {reps} 次，修订 {row['revision']}"


def render_side(case, stage, item):
    old = stage == "before"
    folder = f"{stage}/ui/{case}/"
    start = item["before"]
    end = item["after"]
    records = []
    for n, row in enumerate(start, 1):
        changes = (
            (" → " + plan(end[n - 1]))
            if end and end[n - 1] != row
            else "，不变"
            if end
            else "，未提供确认"
        )
        records.append(f"<p>第 {n} 组　{plan(row)}{changes}</p>")
    action = (
        f"上次第 {item['position']} 组 → 今天第 {item['target']} 组"
        if item["position"]
        else "无可写选项"
    )
    pics = [
        folder + name
        for name in (("summary.png", "advice.png") if old else ("review-390.png", "advice-390.png"))
    ]
    images = "".join(
        f'<a class="shot" href="{path}" data-mode="{n}"><img loading="lazy" src="{path}" width="390" height="844" alt="{VERSION[stage]} {escape(case)} {["练前", "详情"][n]}"></a>'
        for n, path in enumerate(pics)
    )
    trace = "".join(
        link(folder + name, label)
        for name, label in [
            ("ui.json", "工作台回执"),
            ("signed.json.gz", "签发对象"),
            ("checked.png", "已核对"),
            ("confirm.png", "确认"),
            ("changed.png", "写入后"),
            ("other-tab.png", "另一标签页"),
            ("advice-1440.png", "电脑"),
            ("advice-320.png", "窄屏"),
            ("advice-390-150.png", "大字"),
        ]
        if (ROOT / (folder + name)).is_file()
    )
    return f"""<article><h3>{VERSION[stage]}　{action}</h3>{"".join(records)}
      <blockquote>{"<br>".join(escape(t) for t in item["lines"])}</blockquote>{images}
      <p>{trace}</p><details><summary>展开首卡与动作建议原文</summary><pre>{escape(item["summary"])}\n\n{escape(item["advice"])}</pre></details>
      <details><summary>原组、目标和采纳事件</summary><pre>{escape(json.dumps({key: item[key] for key in ("sources", "targets", "adoptions", "status")}, ensure_ascii=False, indent=2))}</pre></details></article>"""


def render(d):
    result = json.dumps(d, ensure_ascii=False, indent=2) + "\n"
    (ROOT / "receipt.json").write_text(result)
    html = [
        """<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>进阶确认 · HealthZIP 4.22</title>
    <style>body{font:17px/1.6 system-ui;background:#eff6fa;color:#102c40;margin:auto;padding:1em;max-width:1040px;overflow-wrap:anywhere}
    nav{display:flex;gap:.7em;flex-wrap:wrap}a{color:#00665c;text-underline-offset:4px}h1{font-size:1.8em}h2{font-size:1.35em}h3{font-size:1.07em;margin:0;color:#00584d}
    section{margin:2em 0}article{background:white;padding:1em;border-radius:18px}.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,370px),1fr));gap:14px}
    img{display:block;width:min(100%,390px);height:auto;margin:.6em auto;border-radius:12px}summary{cursor:pointer;font-weight:650;padding:.55em 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}
    blockquote{padding-left:.75em;border-left:4px solid #00786e;margin:1em 0;min-height:5em}
    button{background:white;color:#00675b;border:1px solid #00675b;border-radius:20px;padding:.35em .9em;font:inherit;margin:0 .5em .6em 0}
    button[aria-pressed=true]{background:#00675b;color:white}section[data-mode="0"] [data-mode="1"],section[data-mode="1"] [data-mode="0"]{display:none}article a{margin-right:.6em}
    article p{margin:.4em 0}section:target h2{color:#00695e}</style>
    <main id="top"><a href="../index.html">回总览</a><h1>确认后，哪一组真的改了</h1>
    <p>9 份服务输入与 9 次正式工作台独立重放。另有 2 条各三轮的确认、5 条旧选项失效、7 条旧流程和 3 条实际保存路径。手机视口 390 × 844，所有数据均为合成。测试许可仅在临时库内启用。</p>
    <p>旧版和新版用相同的训练参数分别建库。点击图片看原大小，展开可追溯各自的真实标识。查看、返回或核对都不会改计划。新版 5 次明确确认只写对应的一组，4 例不提供确认。所有实际重量、次数和余力仍为空，页面保留手填的草稿。</p>"""
    ]
    html.append(
        " · ".join(
            link(p, t)
            for p, t in [
                ("README.md", "规则和复现方法"),
                ("receipt.json", "原组与事件"),
                ("audit.py", "离线核对"),
                ("before/options.json", "4.21 服务"),
                ("after/options.json", "4.22 服务"),
                ("before/red.log", "修前失败"),
                ("green.log", "修后通过"),
            ]
        )
    )
    html.append(
        "<nav>"
        + "".join(f'<a href="#{k}">{v[0]}</a>' for k, v in CASES.items())
        + '<a href="#repeat_same">重复确认</a><a href="#stale">失效与草稿</a></nav>'
    )
    for k, item in d["cases"].items():
        html.append(
            f'<section id="{k}" data-mode="0"><h2>{CASES[k][0]}</h2><p>{CASES[k][1]}</p><button value="0" aria-pressed="true">练前首屏</button><button value="1" aria-pressed="false">动作详情</button><div class="pair">'
        )
        html.extend(render_side(k, s, item[s]) for s in VERSION)
        html.append('</div><a href="#top">返回目录</a></section>')
        if k == "same_trial":
            for mode in ["same", "normal"]:
                html.append(
                    f'<section id="repeat_{mode}"><h2>{"计划本就相同" if mode == "same" else "从常规计划开始"}，连续核对三次</h2><div class="pair">'
                )
                for s in VERSION:
                    repeat = d["repeat"][mode][s]
                    html.append(
                        f"<article><h3>{VERSION[s]}　成功采纳 {repeat['adoptions']} 次</h3><p>计划修订 {' → '.join(map(str, repeat['versions']))}</p>"
                        + link(f"{s}/repeat_{mode}.json", "逐轮签发及事件")
                    )
                    if s == "after":
                        html.append(
                            "".join(
                                link(f"after/repeat/{mode}/cycle-{i}.png", f"第 {i} 轮")
                                for i in [1, 2, 3]
                            )
                        )
                    html.append("</article>")
                html.append("</div></section>")
    html.append(
        '<section id="stale"><h2>提交时依据已变</h2><p>5 次操作均被拒绝，成功采纳和目标改动均为 0。另一个标签页已保存首组时保留它输入的 7 次，其余四次均保留 54 kg、11 次、余力 0 的草稿。</p>'
    )
    for k, message in d["rejected"].items():
        base = "after/stale/" + k + "/"
        html.append(
            f"<h3>{STALE[k]}</h3><p>{escape(message)}</p>"
            + " · ".join(
                link(base + n, t)
                for n, t in [
                    ("active.png", "原选项"),
                    ("rejected.png", "拒绝"),
                    ("receipt.json", "回执"),
                ]
            )
        )
    html.append(
        "<h2>既有流程</h2>"
        + " · ".join(link("regression/" + k + "/receipt.json", k) for k in d["legacy"])
        + " · "
        + link("record/receipt.json", "3 次实际保存")
    )
    html.append(
        '</section></main><script>document.querySelectorAll("button").forEach(b=>b.onclick=()=>{const scope=b.closest("section");scope.dataset.mode=b.value;scope.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",x===b))})</script></html>'
    )
    (ROOT / "index.html").write_text("\n".join(html))


if __name__ == "__main__":
    data = checks()
    render(data)
    print(
        "9 services, 9 workbench paths, 2 x 3 fresh issues, 5 stale rejections, 7 regression and 3 recorded sets passed"
    )
