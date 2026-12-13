"""Produce the offline branch index from the captured product responses."""

from html import escape
from pathlib import Path

from review import get, review

ROOT = Path(__file__).resolve().parent
items = review(ROOT / "screens")
kinds = {"V02": "换序、换重与同日早晚", "V04": "多个部位和多个工作组", "V07": "缺项和真实的零"}
notes = {
    "M06": "上斜放到夹胸之后。原位置的 12 次单列，新位置只比较 21 日的 9 次和 25 日的 8 次。21 日的配对中不应出现跨顺序上斜。",
    "load": "先看 A 行的两个 60 kg 时间段，再看 C 行 21 日的 65 kg。点换重标记可核对 21 和 25 日各自的原组。",
    "same_day_reversal": "11 月 3 日有两场。08:03 的 10 次和 18:03 的 7 次，点击会打开不同场次。",
    "W06": "胸部 21、25 日各睡 450 分钟。背部练在 20、26 日，身体证据为空。切换下拉后看增加能否保持。",
    "duplicate_compound": "同一次平板卧推同时归属胸与肩。两个入口对应同一批原组，月内合计六组。",
    "pull_month": "下拉第 1 组 9→10→11 次，第 2 组 11→9→7 次。划船两组分别维持 10 和 8 次。",
    "pull_week": "本周一天，分别核对下拉第 2 组少 2 次和第 1 组多 1 次。先看第 2 组能否回升。",
    "squat": "使用自由训练中的后蹲，仅按动作对照 10→9 次，不代选身体部位。",
    "third_target_counterexample": "胸背回落都伴随练前静息心率升高。切换到肩部，推举增至 12 次，复核条件也换成能否保持。",
    "W02": "有三项实绩，未选下次训练。只在有安排时核对，不代拟负荷。",
    "W08": "旧训练只在历史范围出现，本周没有实绩。",
    "W09": "工作组和身体记录都为空。先说下一次需要记录什么。",
    "W10": "只有一次 8 次的平板。上一场和上周同期都缺参照。",
    "body": "仅有合成主睡眠记录。显示 7.5 小时，提示继续核对来源和覆盖范围。",
    "ordinary": "有卧推记录、没有部位声明。可比较两组次数。",
    "zero_reps": "杠铃平板卧推中止时实填 0 次。与空库分开，不计入完成组或走势。",
    "zero_rir": "最后一组自报余力为 0。打开原组后，应保留这个零。",
    "no_rir": "动作次数与余力为 0 的用例相同，未填余力的原组标为未填。",
}


def link(file, title):
    assert (ROOT / file).exists(), file
    return f'<a href="{escape(str(file))}">{escape(title)}</a>'


def panel(name):
    directory = Path("screens") / name
    data = get(ROOT / directory / "receipt.json")
    labels = [
        ("390.png", "手机"),
        ("1440.png", "桌面"),
        ("320.png", "320 宽"),
        ("320-150.png", "150% 字号"),
        ("screen.txt", "屏幕文字"),
        ("report.md", "签发原文"),
        ("download.md", "实际下载"),
        ("raw.json", "输入实绩"),
        ("summary.json", "冻结事实"),
        ("receipt.json", "点击与几何"),
    ]
    links = "".join(link(directory / p, t) for p, t in labels)
    html = [
        f'<article id="{name}"><div><h3>{escape(data["title"][1])}</h3><p>{notes[name]}</p><nav>{links}</nav>'
    ]
    areas = data.get("areas", [])
    if not areas:
        text = get(ROOT / directory / "summary.json")["brief"]
        html.append(
            f"<blockquote>{escape(text['finding'])}<br>{escape(text['body'])}<br>{escape(text['action'])}</blockquote>"
        )
    for a in areas:
        html.append(f"<h4>{escape(a['target'])} · {escape(a['heading'])}</h4>")
        if a.get("action_screen"):
            html.append(
                f"<blockquote>{escape(a['body'])}<br>{escape(a['action'])}<br>{escape(a['update'])}</blockquote>"
            )
        html.append("<nav>" + link(directory / a["opened"]["page"], "动作图"))
        if a.get("action_screen"):
            html.append(link(directory / a["action_screen"], "本部位的下一步"))
        if "aligned" in a:
            html.append(link(directory / "area-0-aligned.png", "比上周同期"))
        html.append("</nav><details><summary>实点后的原组</summary><ul>")
        for key, v in a["opened"].items():
            if not isinstance(v, dict):
                continue
            trail = "、".join(dict.fromkeys(r["text"][:10][5:] for r in v["rows"]))
            html.append(
                f"<li>{link(directory / v['screenshot'], v['label'])} · {trail} · {len(v['rows'])} 组</li>"
            )
        html.append("</ul></details>")
    html.append(
        f'</div><a href="{directory}/390.png"><img src="{directory}/390.png" alt="{data["title"][1]}的实际手机首屏" loading="lazy" width="390" height="844"></a></article>'
    )
    return "".join(html)


parts = [
    """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>动作与身体证据 · 18 个分支</title>
<style>
:root{color-scheme:light dark;--bg:#f3f7fb;--ink:#172f43;--accent:#00675a;--box:white;--rule:#c5d9de}
@media(prefers-color-scheme:dark){:root{--bg:#101c29;--ink:#ecf2fa;--accent:#77ebda;--box:#182b3a;--rule:#486070}}
body{margin:0 auto;max-width:61rem;padding:1rem;background:var(--bg);color:var(--ink);font:1rem/1.65 system-ui,sans-serif;overflow-wrap:anywhere}
article{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,15rem);gap:1rem;background:var(--box);border-radius:1.2rem;margin:1rem 0;padding:1.2rem}
h1,h2,h3,h4,p{margin:.4rem 0}h2{margin-top:2rem}h3{font-size:1.25rem}
article:target{outline:3px solid var(--accent)}
a{color:var(--accent);text-underline-offset:.16em} nav{display:flex;flex-wrap:wrap;column-gap:1rem;row-gap:.45rem;padding:.4rem 0}
img{max-width:100%;height:auto;border-radius:.6rem;display:block;margin:auto}
details{padding:.6rem .1rem;border-top:1px solid var(--rule);margin-top:.6rem}summary{cursor:pointer;font-weight:bold} ul{padding-left:1.3rem}
blockquote{margin:.7rem 0;padding-left:.8rem;border-left:.22rem solid var(--rule)}
:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
@media(max-width:640px){article{grid-template-columns:1fr;padding:.85rem}body{padding:.6rem}h1{font-size:1.45rem}}
</style><main><h1>点开一组，查到哪一次？</h1>
<p>18 份真实应用中的合成签发件，72 张首屏。每例可打开实测截图、下载原文和原组。展开“实点后的原组”查看对应证据弹窗。</p>
<nav><a href="#V02">V02　月内转折</a><a href="#V04">V04　组与部位</a><a href="#V07">V07　缺项和零</a><a href="summary.json">核对结果</a><a href="README.md">范围与复跑</a></nav>"""
]
for k, title in kinds.items():
    parts.append(f'<h2 id="{k}">{k} · {title}</h2><nav>')
    rows = [item for item in items["cases"] if item["kind"] == k]
    parts.extend(f'<a href="#{r["case"]}">{r["label"]}</a>' for r in rows)
    parts.append("</nav>")
    parts.extend(panel(r["case"]) for r in rows)
parts.append("</main></html>")
(ROOT / "index.html").write_text("\n".join(parts))
