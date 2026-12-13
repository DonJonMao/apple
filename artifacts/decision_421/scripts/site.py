"""Render the offline comparison directly from the actual signed evidence."""

import json
from html import escape as e
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def get(path):
    return json.loads((root / path).read_bytes())


def link(file, caption):
    return f'<a href="{e(str(file))}">{e(caption)}</a>'


def photo(file, caption):
    return f'<a href="{file}"><img loading="lazy" src="{file}" alt="{e(caption)}"></a>'


def links(*pairs):
    return '<div class="links">' + "".join(link(*item) for item in pairs) + "</div>"


def report(path):
    return get(path + "/signature.json")["observation_summary"]["brief"]


style = """
*{box-sizing:border-box}body{margin:0;background:#f4f5ef;color:#1b2d31;font:16px/1.65 system-ui,"Microsoft Yahei",sans-serif;overflow-wrap:anywhere}
main{max-width:1230px;margin:auto;padding:22px clamp(12px,3vw,38px) 65px}
header{background:#123738;color:#f5fffa}header div{max-width:1230px;margin:auto;padding:20px clamp(12px,3vw,38px)}
header b{color:#8ae4cb;letter-spacing:.04em}h1{font-size:clamp(1.4rem,3vw,2rem);margin:.1em 0}h2{font-size:1.32rem;margin:1.6em 0 .7em}h3{font-size:1.07rem;line-height:1.5;margin:4px 0 8px}
p{margin:6px 0 12px}a{color:#006460;text-decoration-thickness:1px;text-underline-offset:4px}a:hover,a:focus{color:#a34b12}
nav,.links{display:flex;gap:6px 14px;flex-wrap:wrap}.links{font-size:.93rem;margin-top:auto}
.grid,.pair,.steps{display:grid;gap:13px;grid-template-columns:repeat(3,minmax(0,1fr));align-items:stretch}
.pair,.steps{grid-template-columns:repeat(2,minmax(0,1fr))}.grid>div,.steps>div,article,details{padding:17px;background:white;border:1px solid #cedbd6;border-radius:13px;min-width:0}
.grid>div,.steps>div{display:flex;flex-flow:column;border-top:4px solid #158879}
.steps>div{margin-top:13px;background:#e9f4ef;border-color:#aacdc3}small,.note{font-size:.91rem;color:#4d6563}
article+article{border-top:4px solid #138075}details{margin:10px 0;padding:14px}details[open]{padding-bottom:18px}
summary{cursor:pointer;font-weight:650}summary:hover{color:#006460}
summary em{font-size:.86rem;font-weight:400;color:#526b67;margin-left:10px}
img{display:block;width:min(100%,330px);height:auto;border-radius:10px;margin:14px auto}
.pair{margin:12px 0}section{scroll-margin-top:14px}ul{padding-left:18px}details:target{outline:3px solid #82c8be}
code{background:#efeee5;padding:2px 4px}footer{margin-top:30px;color:#46615f}
.short{display:none}
@media(max-width:780px){.short{display:block}.fulltext,.grid small{display:none}header div{padding-block:13px}.grid,.pair,.steps{grid-template-columns:minmax(0,1fr)}.grid>div,.steps>div,article,details{padding:12px}.steps>div+div{margin-top:0}}
"""


def lead():
    panels = []
    for key, title, subtitle in [
        ("week", "周末 · 这次又少了多少", "11 月 23 日至 29 日"),
        ("month", "月末 · 月中提高保持住了吗", "11 月 1 日至 30 日"),
        ("review", "到场 · 先录哪组", "12 月 5 日 17:10"),
    ]:
        path = "after/new/A"
        if key == "review":
            c = get(path + "/reading.json")
            text = c["action"]
            where = path + "/review-390.png"
            other = links(
                (where, "手机首卡"),
                (path + "/record.png", "点击首组"),
                (path + "/receipt.json", "只读回执"),
            )
        else:
            path += "/" + key
            text = report(path)["finding"]
            where = path + "/history-390.png"
            other = links(
                (where, "手机原图"),
                (path + "/history.md", "实际下载"),
                (path + "/body.png", "看配对"),
            )
        short = {
            "week": "本周仅 1 场。两项卧推第 1 组从 10 降至 8 次，夹胸仍为 12 次。",
            "month": "两项卧推月初 8 次，16 日达到 12 次，随后回到 10、8 次。较短睡眠解释不了回落。",
            "review": "若状态未变、热身正常，先记平板第 1 组。60 kg × 8–12 次，上次刚到下限。轮到上斜再看能否回升。",
        }[key]
        panels.append(
            f'<div><small>{subtitle}</small><h3>{title}</h3><p class="fulltext">{e(text)}</p><p class="short">{e(short)}</p>{other}</div>'
        )
    return '<div class="grid">' + "".join(panels) + "</div>"


def compare_reports(path):
    out = ""
    for sig in sorted((root / "after/new" / path).glob("*/signature.json")):
        key = sig.parent.name
        out += (
            "<h3>"
            + {
                "week": "周报",
                "month": "月报",
                "mid": "月中周报",
                "wed": "周三截止周报",
                "next": "只存首组后的下一周",
            }[key]
            + '</h3><div class="pair">'
        )
        for phase, label in (("before", "4.20"), ("after", "4.21")):
            base = f"{phase}/new/{path}/{key}"
            parts = report(base)
            items = [(base + "/report.md", "原文"), (base + "/signature.json", "签发与引用")]
            for file, caption in [
                ("history.md", "下载"),
                ("history-390.png", "390"),
                ("history-1440.png", "桌面"),
                ("history-320.png", "窄屏"),
                ("history-320-150.png", "150%"),
                ("finding.png", "结论原组"),
                ("action.png", "行动原组"),
                ("body.png", "配对原组"),
                ("history.json", "回执"),
            ]:
                if (root / base / file).is_file():
                    items.append((base + "/" + file, caption))
            out += (
                "<article><small>"
                + label
                + "</small>"
                + "".join(
                    "<p>" + e(parts[k]) + "</p>"
                    for k in ("finding", "body", "action", "safety", "update")
                    if parts.get(k)
                )
                + links(*items)
                + "</article>"
            )
        out += "</div>"
    return out


def sample(name, title):
    out = f'<details id="{name}"><summary>{e(title)} <em>{name}</em></summary><div class="pair">'
    for phase, label in (("before", "原来 · 4.20"), ("after", "现在 · 4.21")):
        path = f"{phase}/new/{name}"
        card = get(path + "/reading.json")
        rec = get(path + "/receipt.json")
        txt = "".join(
            "<p>" + e(card[k]) + "</p>"
            for k in [
                "headline",
                "action",
                "current_plan",
                "group_changes",
                "body",
                "brief",
                "followup",
                "reassess",
            ]
            if card.get(k)
        )
        controls = links(
            *[
                (path + "/" + f, caption)
                for f, caption in [
                    ("inputs.json", "输入"),
                    ("session.json", "本场计划"),
                    ("records.json", "历史原组"),
                    ("review.json.gz", "原签发"),
                    ("reading.json", "完整判断"),
                    ("reading.txt", "工作台文字"),
                    ("record.png", "焦点截图"),
                    ("receipt.json", "点击回执"),
                    ("review-320.png", "320"),
                    ("review-1440.png", "桌面"),
                    ("review-320-150.png", "大字"),
                ]
                if (root / path / f).exists()
            ]
        )
        entry = rec["focus"]
        current = rec["before"]["instances"][0]["sets"][0]
        out += f'<article><h3>{label}</h3>{txt}<p class="note">点「{e(entry["caption"])}」定位第 1 项第 1 工作组。打开时单位待确认，未填实绩，计划修订 {current["revision"]} 不变。</p>{controls}{photo(path + "/review-390.png", title + " " + label)}</article>'
    out += "</div>"
    if name == "A":
        out += '<h3>随后只保存平板第 1 组</h3><div class="pair">'
        for phase in ("before", "after"):
            path = phase + "/new/A"
            next_card = get(path + "/next/reading.json")
            out += (
                "<article><p>"
                + e(next_card["action"])
                + "</p><p>"
                + e(next_card["followup"])
                + "</p>"
                + links(
                    (path + "/saved.json", "训练结束时的实际记录"),
                    (path + "/next/receipt.json", "更新组与旧签发"),
                    (path + "/next/reading.json", "下次首卡"),
                    (path + "/next/review.json.gz", "下次签发"),
                )
                + "</article>"
            )
        out += "</div>"
    kind = name.partition("-")[0]
    if kind in ("gap", "third", "two", "opposed"):
        out += links(
            (f"flow/index.html#{kind}-first", "工作台只保存首组"),
            (f"flow/index.html#{kind}-both", "另一路再保存观察组"),
        )
    return out + compare_reports(name) + "</details>"


plan = {
    "base": "三组负荷不变，追踪第 2 组",
    "third": "只有第 3 组换为 55 kg",
    "first": "只有第 1 组换为 55 kg",
    "two": "第 2、3 组分别为 55、50 kg",
    "gap": "首组目标 11–13 次",
    "third_pain": "另报局部不适",
    "third_tired": "另报明显疲劳",
}
effort = {
    "single": "仅平板余力增加",
    "opposed": "平板增加，上斜降到 0",
    "swapped": "交换两个方向",
    "last_two": "只改后两项",
    "dip": "余力先降后回升",
    "peak": "余力先升后回落",
    "tail": "次数回落后，后两次余力由 2 降至 0",
}
extra = {
    "A": "两端约定 180 秒，实际休息未填",
    "B": "两端未约定休息",
    "C": "今天改约定为 120 秒",
    "A-month": "同样的月报，不先签周报",
    "A-mid": "月中先签周报，月底新增实绩",
    "A-wed": "周三截止与上周同期",
    "back": "高位下拉回落，划船持平",
    "back-reversed": "反转下拉发生顺序",
    "back-extra": "额外增加无关训练",
    "reverse-order": "改变动作排列，余力归属不变",
}
cases = get("checks/audit39.json")["cases"]


def label(n):
    if n in extra:
        return extra[n]
    if n in effort:
        return effort[n]
    k, mode = n.split("-")
    return (
        plan[k]
        + " · "
        + {"plain": "未签报告", "week": "已签周报", "month": "仅月报", "both": "周月均签"}[mode]
    )


def page():
    saved = get("after/new/A/next/receipt.json")["only_this_set_changed"]
    p = "after/new/A"
    html = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HealthZIP 4.21 · 训练决策对照</title><style>'
        + style
        + "</style><body>"
    )
    html += (
        "<header><div><b>HealthZIP　/　4.21　·　本地验收</b><h1>同一位训练者，从周报到下一组</h1>上海时间　·　合成训练记录　·　签发对照</div></header><main>"
        + lead()
    )
    html += (
        '<div class="steps"><div><h3>12 月 5 日 · 只保存平板</h3><p>17:14 实做合计外重 60 kg × 10 次，自报余力 2 次。实际休息没有填。上斜、夹胸保持未填写。</p>'
        + links(
            (p + "/saved.json", "服务保存结果"),
            (p + "/next/receipt.json", "未重签旧回顾"),
            ("flow/index.html", "另看正式工作台实填"),
        )
        + "</div>"
    )
    html += (
        "<div><h3>12 月 6 日周报与 8 日练前</h3><p>"
        + e(report(p + "/next")["finding"].split("胸大肌｜")[0])
        + "</p>"
        + links(
            (p + "/next/report.md", "周报原文"),
            (p + "/next/reading.json", "下次核对上斜"),
            ("#A", "完整前后对照"),
        )
        + "</div></div>"
    )
    assert saved["reps"] == 10
    html += (
        "<h2>按问题查证</h2><nav>"
        + "".join(
            link(f, t)
            for f, t in [
                ("#third-week", "多组换重"),
                ("#gap-week", "首组目标"),
                ("#opposed", "余力相反"),
                ("#B", "休息未约定"),
                ("#C", "今天改约定"),
                ("#back", "背部留出"),
                ("reports/index.html", "周月报与原组"),
                ("flow/index.html", "训练实填"),
                ("options/index.html", "进阶许可与过期"),
                ("original.html", "原有 28 例"),
                ("review.md", "独立审阅"),
                ("acceptance.md", "验收与限制"),
                ("replay.md", "复现与回滚"),
                ("files.md", "改动清单"),
                ("healthzip-4.21.patch", "代码补丁"),
            ]
        )
        + "</nav>"
    )
    html += '<p class="note">这里的首卡点击只定位组位。A 的下一份报告来自同一临时库中的显式服务保存。工作台实填和候选采纳各用独立数据库，按各自的签发与操作回执核对。点击图片看原尺寸。</p>'
    multi = [n for n in cases if n.endswith(("-plain", "-week"))]
    for title, names in [
        ("同一人和休息条件", list(extra)[:6]),
        ("逐组核对 · 7 种计划与状态，各跑两次", multi),
        ("自报余力 · 7 种序列", list(effort)),
        (
            "留出、顺序与报告组合",
            [n for n in cases if n not in [*multi, *list(extra)[:6], *effort]],
        ),
    ]:
        html += (
            "<section><h2>"
            + title
            + "</h2>"
            + "".join(sample(n, label(n)) for n in names)
            + "</section>"
        )
    html += (
        "<footer>"
        + links(
            ("checks/audit39.json", "39 组合核对结果"),
            ("checks/full-04/summary.json", "全量测试明细"),
            ("scale/summary.json", "性能原始结果"),
            ("compat.html", "旧报告及回执"),
            ("manifest.sha256", "文件校验值"),
        )
        + "不使用生产数据，不代表训练效果。所有截图来自本地浏览器。</footer></main>"
    )
    html += '<script>function show(){const target=document.getElementById(location.hash.slice(1));if(target instanceof HTMLDetailsElement){target.open=true;target.scrollIntoView()}}addEventListener("hashchange",show);show()</script></body></html>'
    return html


(root / "index.html").write_text(page())
compat = (
    '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>旧签发兼容</title><style>'
    + style
    + "</style><main><h1>旧版本签发与新版本重开</h1><p>相同合成库，每份服务读取 31 次，在 390 与 1440 宽打开历史并下载两次。版本号、原文、可见文字、原数据库内容与对象摘要均核对一致。</p>"
)
for v in ("417", "418", "419", "420"):
    compat += "<h2>4." + v[1:] + "</h2>"
    for case in ("ordinary", "M01", "W02"):
        compat += "<h3>" + case + '</h3><div class="pair">'
        for mode, tag in [("old", "原版"), ("new", "4.21 重开")]:
            path = f"compat/{v}/{mode}/{case}"
            compat += (
                "<article>"
                + tag
                + links(
                    *[
                        (path + "/" + f, t)
                        for f, t in [
                            ("report.md", "原文"),
                            ("history-390.md", "手机下载"),
                            ("history-1440.md", "桌面下载"),
                            ("history-390.png", "手机图"),
                            ("history-1440.png", "桌面图"),
                            ("signature.json", "签发"),
                            ("receipt.json", "回执"),
                        ]
                    ]
                )
                + "</article>"
            )
        compat += "</div>"
compat += (
    "<h2>重新签发的三项对照</h2>"
    + links(*[(f"regression/{n}/history.md", n + " 下载") for n in ("M01", "M06", "W02")])
    + "</main></html>"
)
(root / "compat.html").write_text(compat)
