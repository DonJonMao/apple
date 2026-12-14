"""Build the local case ledger from real receipts, without a web server."""

import json
from html import escape
from pathlib import Path

from check import EXTRA, GRAPHS, SIZES, TEXT

root = Path(__file__).resolve().parent


def read(file):
    return json.loads((root / file).read_text())


summary = {phase: read(phase + "/measurements.json") for phase in ("before", "after")}
body = [
    """<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1">
<title>图表、行动和限制 · 实测对照</title>
<style>
body{margin:auto;padding:1rem;max-width:62rem;font:1rem/1.5 system-ui,sans-serif;color:#102439;background:#ecf3fa;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
a{color:#006e65;font-weight:600;text-underline-offset:.2em}
h1{font-size:1.6rem}
h2{font-size:1.23rem}
p{margin:.45rem 0}
table{border-collapse:collapse;width:100%}
th,td{padding:.42rem .12rem;border-bottom:1px solid #c9d8e3;text-align:left}
summary{cursor:pointer;min-height:2.75rem;display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
summary:after{content:"展开";color:#006e65;margin-left:auto}
details[open] summary:after{content:"收起"}
details{margin:.6rem 0;background:#fff;padding:.45rem .8rem;border-radius:1.1rem}
small{color:#455c72;font-size:.91rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(21rem,100%),1fr));gap:1.2rem}
img{max-width:100%;aspect-ratio:390/844;border-radius:.75rem}
@media(max-width:360px){body{padding:.6rem}details{padding:.45rem}td,th{font-size:.91rem}}
</style><body>
<a href=../index.html>返回总对照</a>
<h1>哪一步需要滚动才能读完？</h1>
<p>14 例图形报告的行动和限制，按文字下沿分别统计。四个纯文字分支和四个加测场景另列。下表两数依次为行动、限制。</p>
<table><tr><th>视口</th><th>4.22</th><th>4.23</th></tr>"""
]
labels = ["390", "1440", "320", "320 大字"]
for size, label in zip(SIZES, labels):
    nums = [
        "、".join(str(n) + "/14" for n in s["totals"][size]["visible"]) for s in summary.values()
    ]
    body.append(f"<tr><td>{label}</td><td>{nums[0]}</td><td>{nums[1]}</td></tr>")
body.append("""</table>
<p>手机高 844，桌面高 900。大字为 320 宽，根字号 150%。高度单位为 CSS 像素。下沿从视口顶部量到实际正文文字的下边缘，括号内为还需向下滚动的最小距离。按标题或卡片位置不能判断正文是否完整。</p>
<p><a href="before/measurements.json">修前逐项读数</a> · <a href="after/measurements.json">修后逐项读数</a> · <a href="README.md">复测说明</a> · <a href="limitations.md">报告交叉审阅</a> · <a href="#bodies">额外身体证据</a></p>""")
parts = {"before": "4.22", "after": "4.23"}
for title, cases in [("额外场景", EXTRA), ("原图形分支", GRAPHS), ("原文字分支", TEXT)]:
    body.append("<h2>" + title + "</h2>")
    for key in cases:
        label = escape(read("after/" + key + "/receipt.json")["title"][1])
        body.append(
            f'<details id="{key}"><summary><strong>{label}</strong><small>{key}</small></summary><div class=grid>'
        )
        for phase, version in parts.items():
            base = f"{phase}/{key}"
            detail = summary[phase]["cases"][key]
            body.append(
                f'<section><h2>{version}</h2><a href="{base}/390.png"><img src="{base}/390.png" loading="lazy" alt="{version} {label}首屏"></a>'
            )
            if key not in TEXT:
                body.append("<table><tr><th>视口</th><th>行动</th><th>限制</th></tr>")
                for size, w in zip(SIZES, labels):
                    body.append("<tr><td>" + w + "</td>")
                    for c in ["hz-step", "hz-safety"]:
                        metric = detail[size][c]
                        extra = f" (+{metric['scroll']:.1f})" if metric["scroll"] else ""
                        body.append(f"<td>{metric['bottom']:.1f}{extra}</td>")
                    body.append("</tr>")
                body.append("</table>")
            for prefix, links in [
                (
                    "视口",
                    [
                        ("390", "390.png"),
                        ("320", "320.png"),
                        ("大字", "320-150.png"),
                        ("桌面", "1440.png"),
                    ],
                ),
                (
                    "证据",
                    [
                        ("原始组", "raw.json"),
                        ("页面文字", "screen.txt"),
                        ("冻结摘要", "summary.json"),
                        ("签发原文", "report.md"),
                        ("实下原件", "download.md"),
                        ("回执", "receipt.json"),
                    ],
                ),
                (
                    "交互",
                    [
                        ("大字弹层", "large-proof.png"),
                        ("深色", "selected-dark.png"),
                        ("选中", "dense-1.png"),
                        ("缩窄", "dense-2.png"),
                        ("返回", "dense-3.png"),
                        ("身体依据", "area-0-body.png"),
                        ("切部位", "area-1.png"),
                    ],
                ),
            ]:
                available = [
                    f'<a href="{base}/{f}">{text}</a>'
                    for text, f in links
                    if (root / base / f).exists()
                ]
                if available:
                    body.append(
                        "<p><small>" + prefix + "</small>　" + " · ".join(available) + "</p>"
                    )
            body.append("</section>")
        body.append("</div></details>")
body.append('<h2 id="bodies">额外身体证据 · 390 宽</h2>')
body.append('<p>原补测仅签发的五项另行重签并实际点击。另测两类心率变异性共存、睡眠缺口和心率共同出现。下方每项含六个原组，均核对键盘焦点、修订、下载及账本。</p>')
body.append('<p><a href="bodies/expected.md">预置条件</a> · <a href="bodies/inspect_cases.py">驱动</a> · <a href="bodies/initial.log">首次核验器错误</a></p>')
for key, title in [
    ("partial_sleep","两次回落中只有一次睡眠对照，心率仍能核对"),
    ("signals_missing","心率两端缺失"),
    ("signals_late","心率晚到，训练前不可用"),
    ("signals_changed","心率换来源，保留单点"),
    ("signals_no_protocol","心率协议未确认"),
    ("rhr_M09","70 bpm 发生在表现提高时"),
    ("hrv_pair","两类心率变异性分源，月报日期弹层只展示 SDNN"),
]:
    base = "bodies/" + key
    record = read(base+"/receipt.json")
    assert record["verified"] and not record["errors"] and record["return_focus"]
    assert record["bytes_same"] and record["ledger_same"] and record["model_calls"]=="0"
    body.append(f'<h3>{title}</h3><p>')
    for filename, label in [
        ("first.png","全月"), ("day.png","点选"), ("day.txt","点选文字"),
        ("selected-popup.png","依据"), ("originals.json","原组修订"),
        ("samples.json","身体记录"), ("raw.json","训练原组"),
        ("return.png","返回"), ("download.md","实下原件"),
        ("report.md","签发"), ("receipt.json","回执")
    ]:
        body.append(f'<a href="{base}/{filename}">{label}</a>　')
    body.append('</p>')
body.append('<h2 id="large">918 行月报的展开与重开</h2>')
body.append('<p>本月共 312 场、966 组，其中胸部图的三项动作各 306 组。打开逐组数据表才创建 918 行。收起再打开，仍为 918 行。键盘焦点和原始下载均保留。</p>')
body.append('<p><a href="scale/current/first.png">首屏</a> · <a href="scale/current/opened.png">展开</a> · <a href="scale/current/bottom.png">末行</a> · <a href="scale/current/rows.json">逐行核对</a> · <a href="scale/current/receipt.json">回执</a> · <a href="scale/current/download.md">下载原件</a></p>')
body.append('<p>模拟浏览器无法解压时，大图不可用。<a href="scale/fallback/fallback.png">提示</a> · <a href="scale/fallback/signed.png">阅读签发原文</a> · <a href="scale/fallback/receipt.json">下载回执</a> · <a href="scale/README.md">重放与边界</a></p>')
body.append("</body></html>")
(root / "index.html").write_text("\n".join(body))
