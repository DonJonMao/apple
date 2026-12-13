"""Render a portable comparison from saved browser text and signed data."""

from html import escape

from verify import DATA, NOTES, ROOT, audit, read

TITLES = {
    "drop": "平板换重，上斜待查",
    "third": "仅第 3 组换重",
    "two": "第 2、3 组各自换重",
    "gap": "首组下限高 1 次",
    "opposed": "两项余力方向相反",
}
STATES = {
    "awaiting_observation": "未填，仍待观察",
    "observed_level": "次数持平",
    "incompatible_conditions": "换重另记",
    "observed_rise": "次数回升，继续看能否保持",
    "observed_under_changed_conditions": "记录条件有变化，保留限制",
}
STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f4f5ef;color:#172e30;font:16px/1.6 system-ui,sans-serif}
main{margin:auto;max-width:1150px;padding:16px}
h1,h2,h3,h4,p{margin:.65em 0}
h1{font-size:clamp(1.6rem,4vw,2.6rem)}
h2{font-size:1.3rem;border-top:2px solid #163c3c;padding-top:1rem}
h3{color:#856030}
a{color:#036253;text-underline-offset:3px;overflow-wrap:anywhere}
nav,.links{display:flex;gap:5px 15px;flex-wrap:wrap}
nav a{background:#fff;padding:4px 9px;border-radius:4px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
article{background:white;padding:16px;border-radius:12px}
article+article{border:1px solid #a2cec2}
article+article h3{color:#04675c}
.reading{padding:0 0 0 10px;border-left:3px solid #b2d5c6}
img{display:block;width:100%;height:auto;max-width:390px;margin:10px auto;border-radius:9px}
small{display:block;color:#526467;overflow-wrap:anywhere}
details{margin:.8em 0}
summary{cursor:pointer;color:#04675c}
section{margin-bottom:2.5em}
.steps{background:#e1eee7;border-radius:8px;padding:10px}
@media(max-width:680px){.pair{grid-template-columns:1fr}}
"""


def links(path, items):
    refs = [(label, name) for label, name in items if (path / name).is_file()]
    return (
        '<div class="links">'
        + "".join(
            f'<a href="{(path / name).relative_to(ROOT)}">{label}</a>' for label, name in refs
        )
        + "</div>"
    )


def title(name, extra):
    case, branch = name.split("-")
    variant = "只存首组" if branch == "first" else "再存重点组"
    return TITLES[case] + " · " + variant + (" · 另记休息" if extra else "")


def link_id(name, extra):
    return ("rest-" if extra else "") + name


def card(path, stage):
    if stage in ("prior", "next"):
        body = read(path / stage / "signature.json")["observation_summary"]["brief"]
        lines = [body.get(k) for k in ("finding", "body", "action", "safety", "update")]
        refs = links(
            path / stage,
            [
                ("工作台截图", "generated.png"),
                ("签发数据", "signature.json"),
                ("实际下载", "generated.md"),
                ("历史下载", "history.md"),
                ("保存后重开", "after-save.md"),
            ],
        )
    else:
        lines = (
            (path / ("review.txt" if stage == "first" else "return.txt"))
            .read_text()
            .splitlines()[2:]
        )
        refs = links(
            path,
            [
                ("原文", "review.txt"),
                ("签发", "issue.json.gz"),
                ("390 宽", "review-390.png"),
                ("桌面", "review-1440.png"),
                ("320 宽", "review-320.png"),
                ("大字号", "review-390-150.png"),
                ("原组", "history.png"),
                ("逐组展开", "review-group.png"),
                ("逐组证据", "review-groups.json"),
                ("桌面定位", "record-1440.png"),
                ("320 定位", "record-320.png"),
                ("大字定位", "record-390-150.png"),
                ("布局", "geometry.json"),
            ]
            if stage == "first"
            else [
                ("原文", "return.txt"),
                ("签发", "return.json.gz"),
                ("手机", "return-390.png"),
                ("新场计划", "return-plan.json"),
                ("逐组展开", "return-group.png"),
                ("逐组证据", "return-groups.json"),
                ("定位", "return-record.png"),
            ],
        )
    return (
        '<div class="reading">'
        + "".join(f"<p>{escape(x)}</p>" for x in lines if x)
        + "</div>"
        + refs
    )


def column(path, version, evidence):
    rec = read(path / "receipt.json")
    mobile = (path / "review-390.png").relative_to(ROOT)
    group_lines = ""
    for i, item in enumerate(evidence["groups"]):
        label = f"{item['exercise']}第 {item['group']} 组"
        if "new" in item:
            actual = f" · {item['load']:g} kg × {item['actual']} 次，余力 {item['rir']:g} 次"
            key = "first" if i == 0 else "later"
            refs = links(
                path,
                [
                    ("定位", "record.png" if i == 0 else "locked-next.png"),
                    ("确认", key + "-saved.png"),
                    ("详情", key + "-fields.png"),
                    ("快捷保存", key + "-quick.json"),
                    ("最终实绩", key + "-actual.json"),
                ],
            )
            group_lines += f"<p>{label}{actual}。{STATES[item['status']]}。</p><small>{item['new']} · 修订 {item['new_revision']}</small>{refs}"
        else:
            group_lines += f"<p>{label} · {STATES[item['status']]}。</p>"
    anchor = links(
        path,
        [
            ("输入", "inputs.json"),
            ("数据库及点击回执", "receipt.json"),
            ("完成训练", "finished.png"),
        ],
    )
    order = ""
    if path.name == "drop-first" and path.parent.name == "after":
        focus = rec["return_focus"]
        interim = ROOT / "checks/interim/order"
        controls = links(
            interim,
            [
                ("调整前的新场顺序", "drop-first/return-390.png"),
                ("调整前的单位选择", "A/record.png"),
            ],
        )
        order = (
            f'<p class="steps">点「{escape(focus["caption"])}」后，光标落在平板首组。'
            f"此时实际单位仍未选择。</p><small>焦点 UUID · {focus['set']}</small>{controls}"
        )
    return f"""<article><h3>{version}</h3>
<details><summary>11 月 29 日周报</summary>{card(path, "prior")}</details>
<h4>12 月 5 日练前</h4>
<a href="{mobile}"><img loading="lazy" width="390" height="844" src="{mobile}" alt="{version}首卡"></a>
<details><summary>练前全文、不同屏宽与来源</summary>{card(path, "first")}</details>
<h4>实际点击与保存</h4>
<p>先点「{escape(rec["first"]["caption"])}」，首组锁定后点「{escape(rec["later"]["caption"])}」。</p>
{group_lines}{anchor}
<h4>12 月 6 日周报</h4>{card(path, "next")}
<h4>12 月 8 日新一场练前</h4>{card(path, "return")}{order}
</article>"""


def main():
    evidence = audit()
    nav, sections = [], []
    for extra, name in DATA:
        key = link_id(name, extra)
        heading = title(name, extra)
        nav.append(f'<a href="#{key}">{heading}</a>')
        copies = []
        for phase, version in (("before", "4.20 修前"), ("after", "4.21 候选")):
            path = ROOT / extra / phase / name
            copies.append(column(path, version, evidence[str(path.relative_to(ROOT))]))
        spec = read(ROOT / extra / "after" / name / "inputs.json")
        notes = NOTES[spec["case"]]
        if spec["branch"] == "both":
            notes += (
                " 重点组组前休息"
                + ("手记 185 秒" if spec["later"]["rest"] else "未手记")
                + "，两组时刻相隔 200 秒。"
            )
        else:
            notes += " 只定位到下一组，未输入。"
        sections.append(
            f'<section id="{key}"><h2>{heading}</h2><p class="steps">{notes}</p><div class="pair">{"".join(copies)}</div><p><a href="#top">回到目录 ↑</a></p></section>'
        )
    html = f"""<!doctype html><html lang="zh-Hans"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>工作台实录 · HealthZIP 4.21</title><style>{STYLE}</style>
<main id="top"><h1>上周的问题，今天有结果吗？</h1>
<p>5 种计划和实绩组合，各走两条独立路径。最后两条只改变手记休息。每次从隔离数据库开始，以合成时钟在本机 Chromium 使用工作台。点击首卡可看原图。</p>
<p>12 月 5 日的首组锁定后不重签。12 月 6 日生成新周报，12 月 8 日另开一场核对。两条平板 65 kg 路径分别是独立的 9 次和 11 次记录。合计外重与每只重量按组保存。</p>
<p><a href="README.md">复核结论与重放方法</a> · <a href="verification.json">逐组证据</a> · <a href="verify.py">离线核对程序</a></p>
<nav>{"".join(nav)}</nav>{"".join(sections)}</main></html>"""
    (ROOT / "index.html").write_text(html)


if __name__ == "__main__":
    main()
