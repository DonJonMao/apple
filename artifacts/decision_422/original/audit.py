"""Offline independent checks of original HZ421 scripts, product issues, and UI receipts."""

import gzip
import hashlib
import json
import re
from functools import lru_cache
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = json.loads((HERE / "comparison.json").read_bytes())
CASES = INPUT["pairs"]
STAGES = {key: HERE.parent / key / "original" for key in ("before", "after")}
FIELDS = (
    "headline",
    "brief",
    "action",
    "body",
    "followup",
    "reassess",
    "current_plan",
    "group_changes",
)
CHECKS = {
    "level_after_drop": ("低于 11 月 16 日的 12 次", "回升"),
    "level_alone": ("6→6→6 次", "下限比上次的 6 次多 2 次"),
    "lower_range": ("5–7 次", "上次 6 次在范围内"),
    "at_floor": ("8 次恰到下限",),
    "at_ceiling": ("8 次恰到上限",),
    "under_target": ("10–12 次", "下限比上次的 8 次多 2 次"),
    "steady_effort": ("8→8→8 次",),
    "more_effort": ("自报余力减少（3→2→0 次）",),
    "less_effort": ("自报余力增加（0→2→3 次）",),
    "short_one_min": ("同源 3 晚", "少 1 分钟", "12→10→8"),
    "normal_min": ("同源 3 晚", "相同", "12→10→8"),
    "short_many_min": ("3 小时 45 分", "少 225 分钟", "12→10→8"),
    "plateau": ("最近两次均为 8 次", "低于 11 月 16 日的 11 次"),
    "turn": ("7→12→10 次", "回落是否重复"),
    "drop": ("65 kg", "轮到上斜哑铃卧推", "12→10→8 次"),
    "drop_original": ("上斜哑铃卧推第 1 组", "12→10→8 次", "看第 1 组"),
    "below_range": ("10–12 次", "下限比上次的 6 次多 4 次"),
    "above_range": ("6–8 次", "超出上限 5 次", "不自行加量"),
    "one_minute": ("同源 4 晚", "少 1 分钟", "11→10→8 次"),
    "unchanged_sleep": ("同源 4 晚", "相同", "11→10→8 次"),
    "in_range": ("上次 6 次在范围内", "每只 20 kg", "下限比上次的 6 次多 2 次"),
    "steady": ("8→8→8 次",),
    "bench_lower": ("10–12 次", "下限比上次的 8 次多 2 次"),
    "bench_ok": ("7–9 次", "上次 8 次在范围内"),
    "first": ("只有第 1 组改为合计外重 55 kg", "轮到第 2 组", "10→9→8 次", "前面组的计划已变"),
    "third": ("只有第 3 组改为合计外重 55 kg", "轮到第 2 组", "10→9→8 次"),
    "base": ("重点看第 2 组", "10→9→8 次"),
    "two": ("第 2 组改为合计外重 55 kg", "第 3 组改为合计外重 50 kg"),
    "gap": ("下限比上次的 10 次多 1 次", "轮到第 2 组", "10→9→8 次"),
    "third_pain": ("相关不适", "先处理当天状态"),
    "third_tired": ("明显疲劳", "先处理当天状态"),
    "only_incline": ("上斜哑铃卧推第 1 组次数没变", "3→2→0 次"),
    "bench_up_only": ("杠铃平板卧推第 1 组次数没变", "0→2→3 次"),
    "opposed": ("0→2→3 次", "3→2→0 次"),
    "opposed_reverse": ("3→2→0 次", "0→2→3 次"),
    "turn_down": ("1→4→2 次", "仍高于起点"),
    "turn_up": ("3→0→2 次", "仍低于起点"),
    "other_drop": ("12→10→8 次", "上斜哑铃卧推第 1 组次数没变", "3→2→0 次"),
    "drop_then_rir": ("低于 11 月 16 日的 12 次", "2→0 次", "回升会削弱"),
    "secondary_flat_after_drop": ("上斜哑铃卧推第 1 组", "低于 11 月 16 日的 12 次", "2→0 次"),
    "secondary_both": (
        "上斜哑铃卧推第 1 组次数没变",
        "绳索夹胸第 1 组次数没变",
        "0→2→3 次",
        "3→2→0 次",
    ),
}


@lru_cache
def read(p):
    return json.loads(p.read_bytes())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def trim(card):
    return {key: card[key] for key in FIELDS if isinstance(card.get(key), str)}


def issue(stage, name):
    folder = STAGES[stage]
    spec = CASES[name]
    _, key = name.split("/")
    item = read(folder / spec["source"])[key]
    args = {f: item[f] for f in spec["fields"]}
    digest = sha(
        json.dumps(args, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    )
    assert digest == spec["input_sha256"], (name, "input")
    raw = gzip.decompress((folder / (name + ".json.gz")).read_bytes())
    signed = item.get("signed") or item.get("review") or {}
    assert sha(raw) == (item.get("sha256") or signed["result_sha256"]), (name, "digest")
    result = json.loads(raw)["review"]
    card = result["today_reading"]
    assert trim(card) == trim(item.get("card") or signed["today_reading"]), (name, "reading")
    if stage == "before":
        assert trim(card) == spec["after"], (name, "frozen 4.21 text")
    return result, sha(raw), args


def facts(name, review):
    card = review["today_reading"]
    acts = {a["instance_id"]: a for a in review["actions"]}
    groups = {g["set_uuid"]: g for g in card["groups"]}
    evidence = []
    assert len(groups) == len(card["groups"]) == 3
    for uid, g in groups.items():
        a = acts[g["instance_id"]]
        sel = a["effective_targets"]["sets"][g["set_position"] - 1]
        assert sel["set_uuid"] == uid and sel["revision"] == g["revision"]
        points = {p["id"]: p for s in a["comparison_trajectories"] for p in s["points"]}
        panel = g["panel"]
        end = panel["previous"]
        target = panel["target"]
        assert all(v == sel["target"].get(k) for k, v in target.items()), (name, "plan")
        for p in g["points"]:
            assert p == points[p["id"]] and p["position"] == g["set_position"], (name, "point")
        last = g["points"][-1]
        assert end["id"] == last["id"] and all(
            end[f] == last[f] for f in ("revision", "occurred_at", "value", "unit", "rir")
        ), (name, "last")
        original = next(r for r in a["history"]["records"] if r["set_uuid"] == end["id"])
        assert (
            original["reps"] == end["value"]
            and original["rir"] == end["rir"]
            and original["revision"] == end["revision"]
        )
        lo, hi = target["reps_min"], target["reps_max"]
        r = end["value"]
        relation = (
            "below"
            if r < lo
            else "floor"
            if r == lo
            else "inside"
            if r < hi
            else "ceiling"
            if r == hi
            else "above"
        )
        change = float(original["load_value"]) != target["load_value"]
        if change or name.endswith(("_pain", "_tired")):
            relation = None
        assert panel["relation"] == relation and bool(g["change"]) == change, (name, panel)
        evidence.append(
            dict(
                target=uid,
                revision=g["revision"],
                instance=g["instance_id"],
                label=g["label"],
                position=g["set_position"],
                target_values=target,
                previous=end,
                course=g["course"],
                effort=g["effort"],
                change=g["change"],
                relation=relation,
            )
        )
    for check in card["checks"]:
        g = groups[check["set_uuid"]]
        assert all(check[f] == g[f] for f in ("instance_id", "revision", "set_position"))
        pts = {p["id"]: p for p in g["points"]}
        assert check["records"][-1]["id"] == g["panel"]["previous"]["id"]
        for ref in check["records"]:
            p = pts[ref["id"]]
            assert all(p[k] == v for k, v in ref.items()), (name, ref)
        assert not g["change"] and check["prompt"] and check["kind"] == "fall"
    key = re.sub(r"(_unissued|True|False|_plain)$", "", name.split("/")[1])
    expect = CHECKS[key]
    text = " ".join(trim(card).values())
    assert all(x in text for x in expect), (key, expect, text)
    if key in ("opposed", "opposed_reverse", "secondary_both"):
        assert card["action"].index(expect[-2]) < card["action"].index(expect[-1]), name
    if key in ("level_alone", "two", "third_pain", "third_tired", "steady", "steady_effort"):
        assert not card["checks"]
    if key in ("steady_effort", "steady"):
        assert not card["effort_observations"]
    if card["sleep"]:
        sleep = card["sleep"]
        assert (
            sleep["episode_complete"]
            and sleep["baseline_median"] == 450
            and sleep["value"] in (449, 450, 225)
        )
        assert "完整" not in card["body"] and "单晚不能判断恢复" in card["body"]
    return dict(assertions=expect, groups=evidence, checks=card["checks"])


def phone(stage):
    root = STAGES[stage]
    for sub in ("new_ui", "signals", "extras/browser"):
        if sub == "extras/browser":
            cases = {p.parent.name: read(p) for p in (root / sub).glob("*/meta.json")}
        else:
            data = read(root / sub / "receipt.json")
            assert data["real_model_calls"] == 0
            cases = data["cases"]
        assert len(cases) == {"signals": 9, "new_ui": 11, "extras/browser": 6}[sub]
        for k, v in cases.items():
            folder = (
                "extras"
                if sub == "extras/browser"
                else "fresh"
                if sub == "signals"
                else "plans_holdout"
                if "plans_holdout/" + k in CASES
                else "rir_holdout"
            )
            name = folder + "/" + k
            path = sub + "/" + k
            image = v.get("picture") or v["screen"]
            assert image["viewport"] == dict(width=390, height=844)
            assert image["sha256"] == sha((root / path / image["file"]).read_bytes())
            assert (
                image["scroll"] <= image["width"]
                and image["page_scroll"] <= image["page_width"]
                and not image["badControls"]
            ), (stage, name)
            screen = (
                (root / path / "screen.txt").read_text()
                if sub == "extras/browser"
                else v["visible_text"]
            )
            if (root / path / "screen.txt").exists():
                assert screen == (root / path / "screen.txt").read_text()
            focus = v.get("focused_set")
            if sub != "extras/browser":
                assert (
                    focus
                    == v["expected_first_workset"]
                    == v["plan_before"][0]["rows"][0]["set_uuid"]
                )
                assert v["selected_position"] == 1 and v["button_text"] in v["button_accessibility"]
                assert v["unchanged"] and v["plan_before"] == v["plan_after"] and not v["errors"]
                assert all(
                    row["completion_state"] == "draft"
                    for item in v["plan_before"]
                    for row in item["rows"]
                )
            issued = v["issued"]
            if stage == "before":
                assert issued["action"] in screen
            else:
                assert not re.search(r"第 (\d+) 组第 \1 组", screen), (name, "duplicate position")
                g = issued["groups"][0]
                panel = g["panel"]
                prev = panel["previous"]
                plan = panel["target"]
                assert "看原组" in screen and "第 1 组" in screen and "查看签发原文" in screen
                assert (
                    f"{plan['reps_min']}–{plan['reps_max']} 次" in screen
                    and f"{prev['value']:g} 次" in screen
                )
                assert panel["load"] in screen and f"自报 RIR {prev['rir']:g}" in screen
                if focus:
                    assert focus == g["set_uuid"]
                if g["change"]:
                    assert "换重" in screen
                if panel["relation"]:
                    assert panel["caption"] in screen, (name, panel, screen)
                assert all(
                    s["sequence"] in screen and s["prompt"] in screen for s in issued["checks"]
                ), name
                for group in issued["groups"]:
                    if group["effort"]:
                        assert group["effort"] in screen, name
                if issued["sleep"]:
                    sleep = issued["sleep"]
                    value = int(sleep["value"])
                    assert (
                        f"{value // 60} 时 {value % 60} 分" in screen
                        and f"同源 {sleep['baseline_daily_n']} 晚" in screen
                    )
                if k in ("dropTrue", "drop_original"):
                    assert "稍后关注 · 上斜哑铃卧推" in screen
            yield (
                name,
                issued,
                dict(
                    screen=screen,
                    path=path,
                    focus=focus,
                    file=image["file"],
                    version=v.get("browser") or data["chromium"],
                    button=v.get("button_text"),
                ),
            )


def link(path, caption):
    assert (HERE / path).is_file(), path
    return f'<a href="{escape(path)}">{escape(caption)}</a>'


def cohort():
    assert __debug__ and len(CASES) == 49 and len(INPUT["scripts"]) == 7
    for root in STAGES.values():
        for path, digest in INPUT["scripts"].items():
            assert sha((root / path).read_bytes()) == digest
    rows = {}
    for name in CASES:
        result = {"source": CASES[name]["source"], "input_sha256": CASES[name]["input_sha256"]}
        for stage in STAGES:
            review, digest, inputs = issue(stage, name)
            result[stage] = dict(
                review_id=review["review_id"],
                digest=digest,
                version=review["today_reading"]["version"],
                text=trim(review["today_reading"]),
            )
            result["inputs"] = inputs
            if stage == "after":
                result.update(facts(name, review))
        result["changed"] = result["before"]["text"] != result["after"]["text"]
        rows[name] = result
    for stage in STAGES:
        for name, issued, ui in phone(stage):
            assert trim(issued) == rows[name][stage]["text"], (stage, name, "service vs UI")
            rows[name][stage]["ui"] = ui
    return rows


def render(rows):
    meta = dict(
        cases=len(rows),
        changed=sum(x["changed"] for x in rows.values()),
        groups=sum(len(x["groups"]) for x in rows.values()),
        checks=sum(len(x["checks"]) for x in rows.values()),
        phones=sum("ui" in x["after"] for x in rows.values()),
        focus=sum(bool(x["after"].get("ui", {}).get("focus")) for x in rows.values()),
    )
    assert (meta["cases"], meta["phones"], meta["focus"]) == (49, 26, 20)
    print(meta)
    (HERE / "receipt.json").write_text(
        json.dumps(dict(count=meta, cases=rows), ensure_ascii=False, indent=2) + "\n"
    )
    html = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>原输入复核 · HealthZIP 4.22</title>
    <style>
    body{max-width:1060px;margin:auto;padding:1em;color:#132c3e;background:#f1f7fa;font:17px/1.65 system-ui;overflow-wrap:anywhere}
    a{color:#006457;text-underline-offset:4px;margin-right:.6em}h1{font-size:1.8em}h2{margin:.3em 0}
    summary{cursor:pointer;padding:.7em;font-weight:650}summary:hover{background:#e6f4f1}details{background:white;border-radius:14px;margin:.5em 0;padding:.3em}
    em{color:#006457;font-style:normal;font-size:.9em}section{padding:.8em;border-radius:10px;background:#f3f7fb}
    .pair{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,375px),1fr))}img{display:block;margin:.6em auto;width:min(100%,390px);height:auto;border-radius:14px}
    h3{font-size:1em}pre{white-space:pre-wrap;overflow-wrap:anywhere}button{padding:.55em .8em;margin:.3em;border:1px solid #006457;border-radius:14px;background:white;color:#006457;font:inherit}
    [aria-pressed=true]{background:#006457;color:white}code{white-space:pre-wrap}
    </style><main><a href="../index.html">回总览</a><h1>相同训练日，今天先录哪一组</h1>"""
    ]
    html.append(f"""<p>原始 7 个脚本均通过哈希核对。49 组输入在两版分别签发，旧版 49 份阅读文字与随包记录一致。新版有 {meta["changed"]} 份文字变化。核对 {meta["groups"]} 个目标和 {meta["checks"]} 个复查项的原组、修订及差值。</p>
      <p>26 份 Chromium 390 × 844 工作台截图。20 次点记录后焦点都落在预期 UUID，计划和草稿行不变。其余 6 份只查看。截图展示实际首屏，展开文字是签发原文，可能需滚动阅读。全部为合成输入，无真实模型或真人试用。</p>""")
    html.append(
        link("receipt.json", "所有输入、原组标识与回执")
        + link("comparison.json", "随包基准")
        + link("README.md", "复现方法")
        + link("audit.py", "核对程序")
    )
    html.append(
        '<nav><button value="all" aria-pressed="true">全部 49</button><button value="phone">有首屏 26</button><button value="focus">点记录 20</button><button value="changed">文字有变</button></nav>'
    )
    for name, row in rows.items():
        ui = row["after"].get("ui", {})
        tags = (
            "all"
            + (" changed" if row["changed"] else "")
            + (" phone" if ui else "")
            + (" focus" if ui.get("focus") else "")
        )
        desc = " · ".join(row["assertions"])
        html.append(
            f'<details data-tags="{tags}" id="{name.split("/")[1]}"><summary>{escape(name)} · {"已点记录" if ui.get("focus") else "查看首屏" if ui else "服务签发"}<br><em>{escape(desc)}</em></summary><div class="pair">'
        )
        for stage, version in zip(STAGES, ("4.21", "4.22")):
            base = f"../{stage}/original/"
            data = row[stage]
            ui = data.get("ui")
            t = data["text"]
            html.append(
                "<section><h2>"
                + version
                + "</h2>"
                + link(base + name + ".json.gz", "签发原件")
                + link(base + row["source"], "输入与摘要")
            )
            if ui:
                path = base + ui["path"] + "/"
                image = path + ui["file"]
                html.append(
                    f'<a href="{image}"><img src="{image}" alt="{escape(name)} {version} 工作台签发首屏" loading="lazy"></a>'
                )
                if ui["focus"]:
                    html.append(
                        link(path + "record-390.png", "点击后")
                        + "<small>焦点 "
                        + ui["focus"]
                        + "</small>"
                    )
            html.append(
                "".join(
                    "<p>" + escape(t[key]) + "</p>"
                    for key in ("action", "body", "reassess")
                    if t.get(key)
                )
                + "</section>"
            )
        html.append(
            "</div><details><summary>原输入与逐组核对</summary><pre>"
            + escape(
                json.dumps(
                    {k: row[k] for k in ("inputs", "groups", "checks")},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            + "</pre></details></details>"
        )
    html.append("""</main><script>
    const items=document.querySelectorAll('[data-tags]'),filters=document.querySelectorAll('button');
    filters.forEach(b=>b.onclick=()=>{filters.forEach(v=>v.setAttribute("aria-pressed",v===b));items.forEach(el=>el.hidden=!el.dataset.tags.split(" ").includes(b.value))})
    const el=document.getElementById(location.hash.slice(1));if(el){el.open=true;el.scrollIntoView()}
    </script></html>""")
    (HERE / "index.html").write_text("\n".join(html))


if __name__ == "__main__":
    render(cohort())
